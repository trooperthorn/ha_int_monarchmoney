"""Tests for the transactions action and the large transaction event."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from gql.transport.exceptions import TransportServerError
from homeassistant.const import STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.monarchmoney.const import (
    CONF_ENABLE_TRANSACTIONS,
    CONF_TOKEN,
    CONF_TRANSACTIONS_COUNT,
    CONF_TRANSACTIONS_MIN_AMOUNT,
    DOMAIN,
    SERVICE_GET_TRANSACTIONS,
)
from custom_components.monarchmoney.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.monarchmoney.models import Transaction

from .const import MOCK_ACCOUNT_ID, MOCK_TOKEN

EVENT_ENTITY = "event.monarch_large_transaction"


def _tx(tx_id: str, amount: float, merchant: str = "Corner Market") -> dict:
    return {
        "id": tx_id,
        "amount": amount,
        "pending": False,
        "date": "2026-12-10",
        "notes": "private note",
        "category": {"id": "10", "name": "Groceries"},
        "merchant": {"id": "m1", "name": merchant, "transactionsCount": 4},
        "account": {"id": "a1", "displayName": "Primary Checking"},
    }


def _response(*items: dict) -> dict:
    return {"allTransactions": {"totalCount": len(items), "results": list(items)}}


def test_transaction_model() -> None:
    """Only the listed fields are kept; odd payloads do not raise."""
    parsed = Transaction.list_from_api(
        _response(_tx("1", -42.5), {"amount": 5}, {"id": 2, "merchant": None})
    )
    assert [t.id for t in parsed] == ["1", "2"]
    assert parsed[0].as_dict() == {
        "id": "1",
        "date": "2026-12-10",
        "amount": -42.5,
        "merchant": "Corner Market",
        "category": "Groceries",
        "account": "Primary Checking",
        "pending": False,
    }
    assert parsed[1].merchant is None
    assert Transaction.list_from_api({}) == []


async def _setup(
    hass: HomeAssistant, api: AsyncMock, options: dict | None = None
) -> MockConfigEntry:
    api.get_transactions = AsyncMock(
        return_value=_response(_tx("2", -900.0), _tx("1", -20.0))
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        unique_id=MOCK_ACCOUNT_ID,
        data={CONF_TOKEN: MOCK_TOKEN},
        options={CONF_ENABLE_TRANSACTIONS: True} if options is None else options,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_event_fires_only_for_new_large_transactions(
    hass: HomeAssistant,
    mock_monarch_api: AsyncMock,
    entity_registry: er.EntityRegistry,
) -> None:
    """Existing transactions are the baseline; small and repeated ones are quiet."""
    entry = await _setup(hass, mock_monarch_api)
    mock_monarch_api.get_transactions.assert_awaited_with(limit=25)
    assert hass.states.get(EVENT_ENTITY).state == STATE_UNKNOWN
    assert (
        entity_registry.async_get(EVENT_ENTITY).unique_id
        == f"{DOMAIN}_{MOCK_ACCOUNT_ID}_transaction_event"
    )

    # A small new one: below the default minimum of 100.
    mock_monarch_api.get_transactions.return_value = _response(
        _tx("3", -15.0), _tx("2", -900.0), _tx("1", -20.0)
    )
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(EVENT_ENTITY).state == STATE_UNKNOWN

    # Two large new ones, a deposit and a charge.
    mock_monarch_api.get_transactions.return_value = _response(
        _tx("5", -250.0, "Hardware Store"), _tx("4", 3000.0, "Employer"), _tx("3", -15.0)
    )
    seen: list[dict] = []

    @callback
    def _record(event: Event[EventStateChangedData]) -> None:
        if event.data["entity_id"] == EVENT_ENTITY:
            seen.append(dict(event.data["new_state"].attributes))

    hass.bus.async_listen("state_changed", _record)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    fired = [attrs for attrs in seen if attrs.get("id")]
    assert [attrs["id"] for attrs in fired[:2]] == ["4", "5"]
    state = hass.states.get(EVENT_ENTITY)
    assert state.attributes["event_type"] == "transaction"
    assert state.attributes["merchant"] == "Hardware Store"
    assert state.attributes["amount"] == -250.0
    assert "notes" not in state.attributes
    fired_at = state.state

    # The same data again fires nothing.
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(EVENT_ENTITY).state == fired_at


async def test_event_baseline_waits_for_a_successful_fetch(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """If the first fetch fails, the next one is the baseline, not a burst."""
    mock_monarch_api.get_transactions = AsyncMock(side_effect=RuntimeError("boom"))
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        unique_id=MOCK_ACCOUNT_ID,
        data={CONF_TOKEN: MOCK_TOKEN},
        options={CONF_ENABLE_TRANSACTIONS: True, CONF_TRANSACTIONS_MIN_AMOUNT: 0},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    mock_monarch_api.get_transactions.side_effect = None
    mock_monarch_api.get_transactions.return_value = _response(_tx("1", -500.0))
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(EVENT_ENTITY).state == STATE_UNKNOWN

    mock_monarch_api.get_transactions.return_value = _response(
        _tx("2", -1.0), _tx("1", -500.0)
    )
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(EVENT_ENTITY).attributes["id"] == "2"


async def test_get_transactions_action(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """The action passes its filters through and returns the reduced fields."""
    await _setup(hass, mock_monarch_api, {CONF_ENABLE_TRANSACTIONS: True, CONF_TRANSACTIONS_COUNT: 10})

    result = await hass.services.async_call(
        DOMAIN, SERVICE_GET_TRANSACTIONS, {}, blocking=True, return_response=True
    )
    mock_monarch_api.get_transactions.assert_awaited_with(limit=10, search="")
    assert [t["id"] for t in result["transactions"]] == ["2", "1"]
    assert set(result["transactions"][0]) == {
        "id", "date", "amount", "merchant", "category", "account", "pending"
    }

    await hass.services.async_call(
        DOMAIN,
        SERVICE_GET_TRANSACTIONS,
        {
            "limit": 3,
            "start_date": "2026-12-01",
            "end_date": "2026-12-14",
            "search": "market",
        },
        blocking=True,
        return_response=True,
    )
    mock_monarch_api.get_transactions.assert_awaited_with(
        limit=3, search="market", start_date="2026-12-01", end_date="2026-12-14"
    )


async def test_get_transactions_action_rejects_bad_calls(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """Bad input and API failures become action errors."""
    entry = await _setup(hass, mock_monarch_api)

    async def call(data: dict) -> dict:
        return await hass.services.async_call(
            DOMAIN, SERVICE_GET_TRANSACTIONS, data, blocking=True, return_response=True
        )

    with pytest.raises(ServiceValidationError):
        await call({"config_entry_id": "missing"})
    with pytest.raises(ServiceValidationError):
        await call({"start_date": "2026-12-14", "end_date": "2026-12-01"})
    with pytest.raises(Exception, match="inclusion"):
        await call({"start_date": "2026-12-14"})
    with pytest.raises(Exception, match="limit"):
        await call({"limit": 5000})

    mock_monarch_api.get_transactions.side_effect = TransportServerError("x", 500)
    with pytest.raises(HomeAssistantError):
        await call({"config_entry_id": entry.entry_id})


async def test_transactions_are_off_by_default_and_removable(
    hass: HomeAssistant,
    mock_monarch_api: AsyncMock,
    entity_registry: er.EntityRegistry,
) -> None:
    """No call, no entity and no action result unless the option is on."""
    entry = await _setup(hass, mock_monarch_api, {})
    mock_monarch_api.get_transactions.assert_not_called()
    assert hass.states.get(EVENT_ENTITY) is None
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, SERVICE_GET_TRANSACTIONS, {}, blocking=True, return_response=True
        )
    mock_monarch_api.get_transactions.assert_not_called()

    hass.config_entries.async_update_entry(
        entry, options={CONF_ENABLE_TRANSACTIONS: True}
    )
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entity_registry.async_get(EVENT_ENTITY) is not None

    hass.config_entries.async_update_entry(entry, options={})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entity_registry.async_get(EVENT_ENTITY) is None


async def test_transaction_diagnostics_carry_a_count_only(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """The diagnostics dump has the count and no merchants or amounts."""
    entry = await _setup(hass, mock_monarch_api)

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["data"]["transaction_count"] == 2
    dump = str(result)
    for private in ("Corner Market", "900.0", "private note"):
        assert private not in dump
