"""Binary sensor platform for Monarch Money institution connections."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_ENABLE_ACCOUNTS, DOMAIN
from .entity import MonarchEntity
from .models import Account
from .update_coordinator import MonarchConfigEntry, MonarchCoordinator

CONNECTION_UNIQUE_ID_PART = "connection_"


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: MonarchConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up one problem sensor per institution login Monarch holds."""
    if not config_entry.options.get(CONF_ENABLE_ACCOUNTS, True):
        return

    coordinator = config_entry.runtime_data
    unique_id = config_entry.unique_id
    known_credential_ids: set[str] = set()

    @callback
    def _add_new_connections() -> None:
        if not coordinator.data:
            return
        new: dict[str, Account] = {}
        for account in coordinator.data.accounts:
            cred_id = account.credential_id
            if cred_id and cred_id not in known_credential_ids and cred_id not in new:
                new[cred_id] = account
        if new:
            known_credential_ids.update(new)
            async_add_entities(
                MonarchConnectionProblemSensor(coordinator, account, unique_id)
                for account in new.values()
            )

    _add_new_connections()
    config_entry.async_on_unload(coordinator.async_add_listener(_add_new_connections))


class MonarchConnectionProblemSensor(MonarchEntity, BinarySensorEntity):
    """On when Monarch reports that an institution login needs attention.

    Monarch sets this when the bank asks for a new login or MFA step, or when
    the data provider dropped the connection. Balances for the accounts behind
    it stop updating until it is fixed in the Monarch app.
    """

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self, coordinator: MonarchCoordinator, account: Account, unique_id: str
    ) -> None:
        """Initialize from any account that uses the credential."""
        super().__init__(coordinator, unique_id)
        self._credential_id = account.credential_id
        self._attr_name = f"Connection {account.institution.name or 'Unknown'}"
        self._attr_unique_id = (
            f"{DOMAIN}_{unique_id}_{CONNECTION_UNIQUE_ID_PART}{account.credential_id}"
        )

    @property
    def _accounts(self) -> list[Account]:
        data = self.coordinator.data
        if not data:
            return []
        return [a for a in data.accounts if a.credential_id == self._credential_id]

    @property
    def available(self) -> bool:
        """Unavailable once no account uses the credential."""
        return super().available and bool(self._accounts)

    @property
    def is_on(self) -> bool | None:
        """Return True when the connection needs attention."""
        accounts = self._accounts
        if not accounts:
            return None
        return any(a.update_required or bool(a.disconnected_at) for a in accounts)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return why the connection is flagged and how many accounts use it."""
        accounts = self._accounts
        return {
            "update_required": any(a.update_required for a in accounts),
            "disconnected_at": next(
                (a.disconnected_at for a in accounts if a.disconnected_at), None
            ),
            "account_count": len(accounts),
        }
