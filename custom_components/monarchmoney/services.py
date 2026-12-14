"""Services for Monarch Money."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from aiohttp import ClientError
from gql.transport.exceptions import TransportError
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv

from monarchmoney import LoginFailedException

from .const import (
    CONF_ENABLE_TRANSACTIONS,
    CONF_TRANSACTIONS_COUNT,
    DEFAULT_TRANSACTIONS_COUNT,
    DOMAIN,
    SERVICE_GET_TRANSACTIONS,
)
from .models import Transaction
from .update_coordinator import MonarchConfigEntry

ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_LIMIT = "limit"
ATTR_START_DATE = "start_date"
ATTR_END_DATE = "end_date"
ATTR_SEARCH = "search"
MAX_SERVICE_LIMIT = 500

GET_TRANSACTIONS_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Optional(ATTR_LIMIT): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=MAX_SERVICE_LIMIT)
        ),
        vol.Inclusive(ATTR_START_DATE, "date_range"): cv.date,
        vol.Inclusive(ATTR_END_DATE, "date_range"): cv.date,
        vol.Optional(ATTR_SEARCH): cv.string,
    }
)


def _error(key: str) -> ServiceValidationError:
    return ServiceValidationError(translation_domain=DOMAIN, translation_key=key)


def _entry_for_call(hass: HomeAssistant, call: ServiceCall) -> MonarchConfigEntry:
    """Find the loaded, transaction-enabled entry the call is for."""
    loaded = [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
    ]
    if entry_id := call.data.get(ATTR_CONFIG_ENTRY_ID):
        loaded = [entry for entry in loaded if entry.entry_id == entry_id]
        if not loaded:
            raise _error("entry_not_loaded")
    elif len(loaded) != 1:
        raise _error("entry_required")
    entry = loaded[0]
    if not entry.options.get(CONF_ENABLE_TRANSACTIONS, False):
        raise _error("transactions_disabled")
    return entry


async def _async_get_transactions(call: ServiceCall) -> dict[str, Any]:
    """Fetch transactions from Monarch and return them to the caller."""
    entry = _entry_for_call(call.hass, call)
    coordinator = entry.runtime_data
    kwargs: dict[str, Any] = {
        "limit": call.data.get(
            ATTR_LIMIT,
            int(entry.options.get(CONF_TRANSACTIONS_COUNT, DEFAULT_TRANSACTIONS_COUNT)),
        ),
        "search": call.data.get(ATTR_SEARCH, ""),
    }
    if ATTR_START_DATE in call.data:
        if call.data[ATTR_START_DATE] > call.data[ATTR_END_DATE]:
            raise _error("date_range_reversed")
        kwargs["start_date"] = call.data[ATTR_START_DATE].isoformat()
        kwargs["end_date"] = call.data[ATTR_END_DATE].isoformat()
    try:
        result = await coordinator.async_fetch_transactions(**kwargs)
    except (LoginFailedException, TransportError, ClientError, TimeoutError) as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="transactions_failed"
        ) from err
    return {
        "transactions": [t.as_dict() for t in Transaction.list_from_api(result)],
    }


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the integration's services."""
    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_TRANSACTIONS,
        _async_get_transactions,
        schema=GET_TRANSACTIONS_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
