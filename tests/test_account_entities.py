"""Tests for the per-account sensors and the connection problem sensors."""

from __future__ import annotations

import copy
from unittest.mock import AsyncMock

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.monarchmoney.const import (
    CONF_ENABLE_ACCOUNTS,
    CONF_TOKEN,
    DOMAIN,
)
from custom_components.monarchmoney.models import Account

from .const import MOCK_ACCOUNT_ID, MOCK_TOKEN

CHECKING = {
    "id": "1001",
    "displayName": "Joint Checking",
    "displayBalance": 1850.25,
    "includeInNetWorth": True,
    "isHidden": False,
    "isAsset": True,
    "isManual": False,
    "deactivatedAt": None,
    "updatedAt": "2026-12-10T10:30:00Z",
    "type": {"name": "depository"},
    "subtype": {"name": "checking"},
    "credential": {
        "id": "cred_bank",
        "updateRequired": False,
        "disconnectedFromDataProviderAt": None,
        "institution": {"name": "First Example Bank"},
    },
    "limit": None,
    "dataProviderCreditLimit": None,
    "apr": None,
    "interestRate": None,
    "minimumPayment": None,
}
SAVINGS = CHECKING | {
    "id": "1002",
    "displayName": "Rainy Day",
    "displayBalance": 9000.0,
    "subtype": {"name": "savings"},
}
CARD = CHECKING | {
    "id": "2001",
    "displayName": "Travel Card",
    "displayBalance": 640.1,
    "isAsset": False,
    "type": {"name": "credit"},
    "subtype": {"name": "credit_card"},
    "credential": {
        "id": "cred_card",
        "updateRequired": True,
        "disconnectedFromDataProviderAt": None,
        "institution": {"name": "Example Card Co"},
    },
    "limit": None,
    "dataProviderCreditLimit": 8000.0,
    "apr": 24.99,
    "minimumPayment": 35.0,
}
HIDDEN = CHECKING | {"id": "3001", "displayName": "Old Hidden", "isHidden": True}
CLOSED = CHECKING | {
    "id": "3002",
    "displayName": "Closed Account",
    "deactivatedAt": "2026-01-01T00:00:00Z",
}
MANUAL_HOUSE = {
    "id": "4001",
    "displayName": "House",
    "displayBalance": 410000.0,
    "includeInNetWorth": True,
    "isHidden": False,
    "isAsset": True,
    "isManual": True,
    "updatedAt": "2026-12-01T00:00:00Z",
    "type": {"name": "real_estate"},
    "credential": None,
}

CHECKING_ENTITY = "sensor.monarch_account_joint_checking"
CARD_ENTITY = "sensor.monarch_account_travel_card"
BANK_CONNECTION = "binary_sensor.monarch_connection_first_example_bank"
CARD_CONNECTION = "binary_sensor.monarch_connection_example_card_co"


def _accounts(*accounts: dict) -> dict:
    return {"accounts": copy.deepcopy(list(accounts))}


async def _setup(
    hass: HomeAssistant, api: AsyncMock, *accounts: dict, options: dict | None = None
) -> MockConfigEntry:
    api.get_accounts.return_value = _accounts(*accounts)
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        unique_id=MOCK_ACCOUNT_ID,
        data={CONF_TOKEN: MOCK_TOKEN},
        options=options or {},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _refresh(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


def test_account_model_reads_connection_and_liability_fields() -> None:
    """The model keeps the new fields and tolerates the older, smaller payload."""
    card = Account.from_api(CARD)
    assert card.subtype == "credit_card"
    assert card.credential_id == "cred_card"
    assert card.update_required is True
    assert card.credit_limit == 8000.0
    assert card.apr == 24.99
    assert card.minimum_payment == 35.0

    house = Account.from_api(MANUAL_HOUSE)
    assert house.credential_id == ""
    assert house.update_required is False
    assert house.credit_limit is None
    assert house.is_manual is True


async def test_one_sensor_per_listed_account(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """Visible accounts get a sensor; hidden and deactivated ones do not."""
    await _setup(
        hass, mock_monarch_api, CHECKING, SAVINGS, CARD, HIDDEN, CLOSED, MANUAL_HOUSE
    )

    checking = hass.states.get(CHECKING_ENTITY)
    assert checking.state == "1850.25"
    assert checking.attributes["institution"] == "First Example Bank"
    assert checking.attributes["account_subtype"] == "checking"
    assert checking.attributes["unit_of_measurement"] == "USD"
    assert "apr" not in checking.attributes

    card = hass.states.get(CARD_ENTITY)
    assert card.state == "640.1"
    assert card.attributes["is_asset"] is False
    assert card.attributes["credit_limit"] == 8000.0
    assert card.attributes["apr"] == 24.99
    assert card.attributes["minimum_payment"] == 35.0

    assert hass.states.get("sensor.monarch_account_house").state == "410000.0"
    assert hass.states.get("sensor.monarch_account_rainy_day") is not None
    assert hass.states.get("sensor.monarch_account_old_hidden") is None
    assert hass.states.get("sensor.monarch_account_closed_account") is None


async def test_unique_ids_use_monarch_ids(
    hass: HomeAssistant,
    mock_monarch_api: AsyncMock,
    entity_registry: er.EntityRegistry,
) -> None:
    """Unique IDs are built from Monarch IDs, so renaming an account is safe."""
    await _setup(hass, mock_monarch_api, CHECKING, CARD)

    assert (
        entity_registry.async_get(CHECKING_ENTITY).unique_id
        == f"{DOMAIN}_{MOCK_ACCOUNT_ID}_account_1001"
    )
    assert (
        entity_registry.async_get(CARD_CONNECTION).unique_id
        == f"{DOMAIN}_{MOCK_ACCOUNT_ID}_connection_cred_card"
    )


async def test_accounts_appear_and_disappear_without_reload(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """A new account gets a sensor on refresh; a removed one goes unavailable."""
    entry = await _setup(hass, mock_monarch_api, CHECKING)
    assert hass.states.get(CARD_ENTITY) is None

    mock_monarch_api.get_accounts.return_value = _accounts(CHECKING, CARD)
    await _refresh(hass, entry)
    assert hass.states.get(CARD_ENTITY).state == "640.1"
    assert hass.states.get(CARD_CONNECTION).state == STATE_ON

    mock_monarch_api.get_accounts.return_value = _accounts(CARD)
    await _refresh(hass, entry)
    assert hass.states.get(CHECKING_ENTITY).state == STATE_UNAVAILABLE
    assert hass.states.get(BANK_CONNECTION).state == STATE_UNAVAILABLE
    assert hass.states.get(CARD_ENTITY).state == "640.1"

    # Hiding an account in Monarch has the same effect as removing it.
    mock_monarch_api.get_accounts.return_value = _accounts(CARD | {"isHidden": True})
    await _refresh(hass, entry)
    assert hass.states.get(CARD_ENTITY).state == STATE_UNAVAILABLE


async def test_connection_problem_sensor(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """One sensor per institution login, on when Monarch flags it."""
    entry = await _setup(hass, mock_monarch_api, CHECKING, SAVINGS, CARD, MANUAL_HOUSE)

    bank = hass.states.get(BANK_CONNECTION)
    assert bank.state == STATE_OFF
    assert bank.attributes["account_count"] == 2
    assert bank.attributes["device_class"] == "problem"
    assert hass.states.get(CARD_CONNECTION).state == STATE_ON
    assert len(hass.states.async_entity_ids("binary_sensor")) == 2

    disconnected = copy.deepcopy(SAVINGS)
    disconnected["credential"]["disconnectedFromDataProviderAt"] = "2026-12-12T00:00:00Z"
    fixed_card = copy.deepcopy(CARD)
    fixed_card["credential"]["updateRequired"] = False
    mock_monarch_api.get_accounts.return_value = _accounts(
        CHECKING, disconnected, fixed_card
    )
    await _refresh(hass, entry)

    bank = hass.states.get(BANK_CONNECTION)
    assert bank.state == STATE_ON
    assert bank.attributes["disconnected_at"] == "2026-12-12T00:00:00Z"
    assert hass.states.get(CARD_CONNECTION).state == STATE_OFF


async def test_disabling_the_option_removes_the_entities(
    hass: HomeAssistant,
    mock_monarch_api: AsyncMock,
    entity_registry: er.EntityRegistry,
) -> None:
    """Turning the option off removes the account and connection entities only."""
    entry = await _setup(hass, mock_monarch_api, CHECKING, CARD)
    assert entity_registry.async_get(CHECKING_ENTITY) is not None
    assert entity_registry.async_get(BANK_CONNECTION) is not None

    hass.config_entries.async_update_entry(
        entry, options={CONF_ENABLE_ACCOUNTS: False}
    )
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert entity_registry.async_get(CHECKING_ENTITY) is None
    assert entity_registry.async_get(CARD_ENTITY) is None
    assert entity_registry.async_get(BANK_CONNECTION) is None
    assert entity_registry.async_get("sensor.monarch_summary_net_worth") is not None
