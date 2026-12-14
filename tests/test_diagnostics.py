"""Tests that the diagnostics dump and the logs leak no account data."""

from __future__ import annotations

import json
import logging
from unittest.mock import AsyncMock

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from custom_components.monarchmoney.const import (
    CONF_ENABLE_AGGREGATED_HOLDINGS,
    CONF_ENABLE_CREDIT_SCORE,
    CONF_ENABLE_HOLDINGS,
    CONF_ENABLE_RECURRING,
    CONF_TOKEN,
    DOMAIN,
)
from custom_components.monarchmoney.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.monarchmoney.models import AccountHoldings

from .const import (
    MOCK_ACCOUNT_ID,
    MOCK_ACCOUNTS_RESPONSE,
    MOCK_CASHFLOW_RESPONSE,
    MOCK_CREDIT_RESPONSE,
    MOCK_EMAIL,
    MOCK_HOLDINGS_RESPONSE,
    MOCK_RECURRING_RESPONSE,
    MOCK_TOKEN,
)

ALL_OPTIONS = {
    CONF_ENABLE_CREDIT_SCORE: True,
    CONF_ENABLE_HOLDINGS: True,
    CONF_ENABLE_AGGREGATED_HOLDINGS: True,
    CONF_ENABLE_RECURRING: True,
}

# Keys whose values identify a person, an account, a merchant or a security.
_PRIVATE_KEYS = {"id", "displayName", "name", "ticker"}
# Keys whose values are amounts of money or scores.
_AMOUNT_KEYS = {
    "displayBalance",
    "totalValue",
    "basis",
    "quantity",
    "amount",
    "sum",
    "sumIncome",
    "sumExpense",
    "savings",
    "score",
}
# Structural words the dump is allowed to contain although fixtures use them
# as names: account types and cashflow group types.
_ALLOWED = {"depository", "credit", "brokerage", "loan", "income", "expense"}


def _private_values(payload: object) -> set[str]:
    """Collect every private string and amount from an API fixture."""
    found: set[str] = set()
    if isinstance(payload, dict):
        for key, value in payload.items():
            if key in _PRIVATE_KEYS and isinstance(value, str) and value:
                found.add(value)
            elif key in _AMOUNT_KEYS and isinstance(value, int | float) and value:
                found.add(str(value))
            else:
                found |= _private_values(value)
    elif isinstance(payload, list):
        for item in payload:
            found |= _private_values(item)
    return found - _ALLOWED


SECRETS = {MOCK_TOKEN, MOCK_EMAIL, MOCK_ACCOUNT_ID}
for _fixture in (
    MOCK_ACCOUNTS_RESPONSE,
    MOCK_CASHFLOW_RESPONSE,
    MOCK_CREDIT_RESPONSE,
    MOCK_HOLDINGS_RESPONSE,
    MOCK_RECURRING_RESPONSE,
):
    SECRETS |= _private_values(_fixture)


async def _setup(hass: HomeAssistant, api: AsyncMock) -> MockConfigEntry:
    # The integration casts account IDs to int for the holdings call.
    accounts = json.loads(json.dumps(MOCK_ACCOUNTS_RESPONSE))
    for number, account in enumerate(accounts["accounts"], start=900001):
        account["id"] = str(number)
    api.get_accounts.return_value = accounts
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title=MOCK_EMAIL,
        unique_id=MOCK_ACCOUNT_ID,
        data={CONF_TOKEN: MOCK_TOKEN},
        options=ALL_OPTIONS,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def test_fixture_scan_finds_the_private_values() -> None:
    """Guard the guard: the leak tests are only as good as this set."""
    assert {"Primary Checking", "Test Bank", "5432.1"} <= SECRETS
    assert len(SECRETS) > 20


async def test_diagnostics_contain_no_account_data(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """The dump describes the data's shape and carries none of its values."""
    entry = await _setup(hass, mock_monarch_api)

    result = await async_get_config_entry_diagnostics(hass, entry)
    # The entry ID and the two timestamps are generated per run. Their digits
    # can spell a short fixture value such as a credit score by chance, so
    # they are left out of the text that is scanned.
    scanned = {
        **result,
        "entry": {
            key: value
            for key, value in result["entry"].items()
            if key not in {"entry_id", "created_at", "modified_at"}
        },
    }
    dump = json.dumps(scanned)

    leaked = sorted(secret for secret in SECRETS if secret in dump)
    assert leaked == []
    assert result["entry"]["data"] == {CONF_TOKEN: "**REDACTED**"}
    assert result["entry"]["title"] == "**REDACTED**"
    assert result["entry"]["unique_id"] == "**REDACTED**"
    assert result["coordinator"]["last_update_success"] is True
    assert len(result["data"]["accounts"]) == len(MOCK_ACCOUNTS_RESPONSE["accounts"])
    assert result["data"]["accounts"][0]["type"] == "depository"
    assert result["data"]["holdings_per_account"]
    assert result["data"]["recurring_count"] > 0
    assert result["data"]["credit_history"]["snapshot_count"] > 0


async def test_debug_logs_contain_no_account_data(
    hass: HomeAssistant,
    mock_monarch_api: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A full setup at debug level logs no name, balance, ID or token."""
    caplog.set_level(logging.DEBUG, logger="custom_components.monarchmoney")
    mock_monarch_api.get_credit_history.side_effect = RuntimeError(
        f"body quoted {MOCK_TOKEN} Primary Checking"
    )

    await _setup(hass, mock_monarch_api)

    text = "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.name.startswith("custom_components.monarchmoney")
    )
    assert "Failed to fetch credit_history: RuntimeError" in text
    leaked = sorted(secret for secret in SECRETS if secret in text)
    assert leaked == []


def test_nested_holding_fallback_logs_no_payload(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The 401(k) fallback path used to log the raw holding node."""
    caplog.set_level(logging.DEBUG, logger="custom_components.monarchmoney")
    account = {"id": "1", "displayName": "Private 401k", "displayBalance": 98765.43}
    payload = {
        "portfolio": {
            "aggregateHoldings": {
                "edges": [
                    {
                        "node": {
                            "id": "h1",
                            "quantity": 12.5,
                            "totalValue": 91234.56,
                            "security": None,
                            "holdings": [
                                {"ticker": "SECRETX", "name": "Secret Fund"}
                            ],
                        }
                    }
                ]
            }
        }
    }

    parsed = AccountHoldings.from_api(account, payload)

    assert parsed.holdings[0].total_value == 98765.43
    assert caplog.records
    text = caplog.text
    for private in ("Private 401k", "98765.43", "91234.56", "SECRETX", "Secret Fund"):
        assert private not in text
