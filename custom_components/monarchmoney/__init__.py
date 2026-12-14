"""The Monarch Money integration."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.typing import ConfigType

from .binary_sensor import CONNECTION_UNIQUE_ID_PART
from .const import (
    CONF_ENABLE_ACCOUNTS,
    CONF_ENABLE_AGGREGATED_HOLDINGS,
    CONF_ENABLE_BUDGETS,
    CONF_ENABLE_CREDIT_SCORE,
    CONF_ENABLE_GOALS,
    CONF_ENABLE_HOLDINGS,
    CONF_ENABLE_RECURRING,
    CONF_ENABLE_TRANSACTIONS,
    CONF_TOKEN,
    DOMAIN,
    PLATFORMS,
)
from .event import TRANSACTION_EVENT_UNIQUE_ID_PART
from .sensor.account import ACCOUNT_UNIQUE_ID_PART
from .sensor.budget import BUDGET_UNIQUE_ID_PART
from .sensor.goal import GOAL_UNIQUE_ID_PART
from .services import async_setup_services
from .update_coordinator import MonarchConfigEntry, MonarchCoordinator

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register services; they exist whether or not an entry is loaded."""
    async_setup_services(hass)
    return True


async def async_migrate_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> bool:
    """Migrate old config entries to current version."""
    if config_entry.version > 3:
        return False
    if config_entry.version < 3:
        # Versions 1 and 2 stored the account password and, optionally, the
        # TOTP seed. Version 3 keeps the session token only. The unique ID is
        # left alone so existing entities keep their identity.
        _LOGGER.debug(
            "Migrating config entry from version %s to 3", config_entry.version
        )
        token = config_entry.data.get(CONF_TOKEN)
        hass.config_entries.async_update_entry(
            config_entry,
            data={CONF_TOKEN: token} if token else {},
            version=3,
        )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: MonarchConfigEntry) -> bool:
    """Set up Monarch Money from a config entry."""
    if not entry.data.get(CONF_TOKEN):
        raise ConfigEntryAuthFailed("No Monarch session token stored; log in again")
    _cleanup_disabled_entities(hass, entry)
    coordinator = MonarchCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: MonarchConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


def _cleanup_disabled_entities(
    hass: HomeAssistant, config_entry: ConfigEntry
) -> None:
    """Remove entity registry entries for optional features that are now disabled."""
    ent_reg = er.async_get(hass)
    entries = er.async_entries_for_config_entry(ent_reg, config_entry.entry_id)
    options = config_entry.options
    uid = config_entry.unique_id
    prefix = f"{DOMAIN}_{uid}_"

    for entry in entries:
        should_remove = False

        # Calendar entities only come from recurring transactions
        if entry.domain == "calendar" and not options.get(
            CONF_ENABLE_RECURRING, False
        ):
            should_remove = True

        # Credit score sensors (per-user: credit_score_{user_id}, legacy: credit_score)
        elif (
            entry.domain == "sensor"
            and not options.get(CONF_ENABLE_CREDIT_SCORE, False)
            and (
                entry.unique_id == f"{prefix}credit_score"
                or entry.unique_id.startswith(f"{prefix}credit_score_")
            )
        ):
            should_remove = True

        # Aggregated holding sensors: unique_id contains "holding_agg_"
        elif (
            entry.domain == "sensor"
            and not options.get(CONF_ENABLE_AGGREGATED_HOLDINGS, False)
            and entry.unique_id.startswith(f"{prefix}holding_agg_")
        ):
            should_remove = True

        # Per-account holding sensors: unique_id contains "holding_acct_"
        elif (
            entry.domain == "sensor"
            and not options.get(CONF_ENABLE_HOLDINGS, False)
            and entry.unique_id.startswith(f"{prefix}holding_acct_")
        ):
            should_remove = True

        # Per-account sensors and the connection problem sensors
        elif not options.get(CONF_ENABLE_ACCOUNTS, True) and (
            (
                entry.domain == "sensor"
                and entry.unique_id.startswith(f"{prefix}{ACCOUNT_UNIQUE_ID_PART}")
            )
            or (
                entry.domain == "binary_sensor"
                and entry.unique_id.startswith(f"{prefix}{CONNECTION_UNIQUE_ID_PART}")
            )
        ):
            should_remove = True

        # Budget sensors
        elif (
            entry.domain == "sensor"
            and not options.get(CONF_ENABLE_BUDGETS, False)
            and entry.unique_id.startswith(f"{prefix}{BUDGET_UNIQUE_ID_PART}")
        ):
            should_remove = True

        # Savings goal sensors
        elif (
            entry.domain == "sensor"
            and not options.get(CONF_ENABLE_GOALS, False)
            and entry.unique_id.startswith(f"{prefix}{GOAL_UNIQUE_ID_PART}")
        ):
            should_remove = True

        # Transaction event entity
        elif (
            entry.domain == "event"
            and not options.get(CONF_ENABLE_TRANSACTIONS, False)
            and entry.unique_id == f"{prefix}{TRANSACTION_EVENT_UNIQUE_ID_PART}"
        ):
            should_remove = True

        if should_remove:
            _LOGGER.debug(
                "Removing entity %s (feature disabled)", entry.entity_id
            )
            ent_reg.async_remove(entry.entity_id)


