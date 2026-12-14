"""Tests for setup, unload, migration, and how update failures are classified."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from aiohttp import ClientError
from gql.transport.exceptions import (
    TransportConnectionFailed,
    TransportQueryError,
    TransportServerError,
)
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from monarchmoney import LoginFailedException
from pytest_homeassistant.common import MockConfigEntry

from custom_components.monarchmoney.const import CONF_TOKEN, DOMAIN
from custom_components.monarchmoney.update_coordinator import MonarchCoordinator

from .const import MOCK_ACCOUNT_ID, MOCK_EMAIL, MOCK_PASSWORD, MOCK_TOKEN


def _entry(**kwargs) -> MockConfigEntry:
    defaults = {
        "domain": DOMAIN,
        "version": 3,
        "unique_id": MOCK_ACCOUNT_ID,
        "data": {CONF_TOKEN: MOCK_TOKEN},
    }
    return MockConfigEntry(**(defaults | kwargs))


def _reauth_in_progress(hass: HomeAssistant) -> bool:
    return any(
        flow["context"]["source"] == SOURCE_REAUTH
        for flow in hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    )


async def test_setup_and_unload(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """A valid token loads the entry and keeps the coordinator on it."""
    entry = _entry()
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert isinstance(entry.runtime_data, MonarchCoordinator)
    assert hass.states.get("sensor.monarch_summary_net_worth") is not None

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


@pytest.mark.parametrize("version", [1, 2])
async def test_migration_strips_password_and_mfa_secret(
    hass: HomeAssistant, mock_monarch_api: AsyncMock, version: int
) -> None:
    """Entries from releases up to 2.1.2 lose every stored secret but the token."""
    entry = _entry(
        version=version,
        unique_id=MOCK_EMAIL,
        data={
            CONF_EMAIL: MOCK_EMAIL,
            CONF_PASSWORD: MOCK_PASSWORD,
            "mfa_secret": "JBSWY3DPEHPK3PXP",
            CONF_TOKEN: MOCK_TOKEN,
        },
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.version == 3
    assert entry.data == {CONF_TOKEN: MOCK_TOKEN}
    assert entry.unique_id == MOCK_EMAIL
    assert entry.state is ConfigEntryState.LOADED


async def test_migrated_entry_without_token_asks_for_login(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """An old entry that never stored a token ends in reauth, not a login."""
    entry = _entry(
        version=2, data={CONF_EMAIL: MOCK_EMAIL, CONF_PASSWORD: MOCK_PASSWORD}
    )
    entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.data == {}
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert _reauth_in_progress(hass)
    mock_monarch_api.login.assert_not_called()


@pytest.mark.parametrize(
    "error",
    [
        TransportServerError("401, message='Unauthorized'", 401),
        TransportServerError("403, message='Forbidden'", 403),
        LoginFailedException("no session"),
    ],
)
async def test_rejected_token_starts_reauth_and_never_logs_in(
    hass: HomeAssistant, mock_monarch_api: AsyncMock, error: Exception
) -> None:
    """A rejected token asks the user to log in; the integration cannot."""
    mock_monarch_api.get_accounts.side_effect = error
    entry = _entry()
    entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert _reauth_in_progress(hass)
    mock_monarch_api.login.assert_not_called()
    mock_monarch_api.multi_factor_authenticate.assert_not_called()


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError(),
        ClientError("dns"),
        TransportConnectionFailed("refused"),
        TransportServerError("500, message='Server Error'", 500),
        # Message text that mentions authentication is not an auth failure.
        TransportQueryError("401 authentication unauthorized"),
    ],
)
async def test_other_failures_retry_without_reauth(
    hass: HomeAssistant, mock_monarch_api: AsyncMock, error: Exception
) -> None:
    """Outages and API errors retry later and leave the credentials alone."""
    mock_monarch_api.get_accounts.side_effect = error
    entry = _entry()
    entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert not _reauth_in_progress(hass)
    mock_monarch_api.login.assert_not_called()
