"""Tests for the Monarch Money config flow.

The flow uses the password and MFA code once and stores only the session
token, so every test that ends in an entry asserts the stored data exactly.
"""

from __future__ import annotations

from collections.abc import Generator
from unittest.mock import AsyncMock, patch

import pytest
from aiohttp import ClientError
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from monarchmoney import (
    CaptchaRequiredException,
    LoginFailedException,
    RequireMFAException,
)
from pytest_homeassistant.common import MockConfigEntry

from custom_components.monarchmoney.config_flow import (
    CREDENTIALS_SCHEMA,
    MFA_SCHEMA,
    MonarchConfigFlow,
    _build_options_schema,
)
from custom_components.monarchmoney.const import CONF_MFA_CODE, CONF_TOKEN, DOMAIN

from .const import MOCK_ACCOUNT_ID, MOCK_EMAIL, MOCK_PASSWORD, MOCK_TOKEN

CREDENTIALS = {CONF_EMAIL: MOCK_EMAIL, CONF_PASSWORD: MOCK_PASSWORD}


@pytest.fixture(autouse=True)
def mock_setup_entry() -> Generator[AsyncMock]:
    """Keep the flow tests from setting up the integration."""
    with patch(
        "custom_components.monarchmoney.async_setup_entry", return_value=True
    ) as mock:
        yield mock


async def _submit_credentials(hass: HomeAssistant) -> dict:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], CREDENTIALS
    )


async def test_user_flow_stores_only_the_token(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """A login without MFA creates an entry holding the token and nothing else."""
    result = await _submit_credentials(hass)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == MOCK_EMAIL
    assert result["data"] == {CONF_TOKEN: MOCK_TOKEN}
    assert result["result"].unique_id == MOCK_ACCOUNT_ID
    assert result["result"].version == 3
    mock_monarch_api.login.assert_awaited_once_with(
        email=MOCK_EMAIL,
        password=MOCK_PASSWORD,
        use_saved_session=False,
        save_session=False,
    )


async def test_user_flow_with_mfa_code(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """An account with MFA asks for a code and still stores only the token."""
    mock_monarch_api.login.side_effect = RequireMFAException("mfa")

    result = await _submit_credentials(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "mfa"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MFA_CODE: " 123456 "}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_TOKEN: MOCK_TOKEN}
    mock_monarch_api.multi_factor_authenticate.assert_awaited_once_with(
        MOCK_EMAIL, MOCK_PASSWORD, "123456"
    )


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (LoginFailedException("Invalid credentials"), "invalid_auth"),
        # "authentication" and "401" in the text must not be read as MFA.
        (LoginFailedException("401 authentication failed"), "invalid_auth"),
        (LoginFailedException("HTTP Code 429: Too Many Requests"), "rate_limited"),
        (CaptchaRequiredException("captcha"), "captcha_required"),
        (ClientError("boom"), "cannot_connect"),
        (TimeoutError(), "cannot_connect"),
    ],
)
async def test_user_flow_errors_then_recovers(
    hass: HomeAssistant, mock_monarch_api: AsyncMock, error: Exception, key: str
) -> None:
    """Each login failure shows its own error and the form can be resubmitted."""
    mock_monarch_api.login.side_effect = error

    result = await _submit_credentials(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": key}

    mock_monarch_api.login.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], CREDENTIALS
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_TOKEN: MOCK_TOKEN}


@pytest.mark.parametrize(
    "error", [RequireMFAException("mfa"), LoginFailedException("bad code")]
)
async def test_bad_mfa_code(
    hass: HomeAssistant, mock_monarch_api: AsyncMock, error: Exception
) -> None:
    """A rejected MFA code keeps the user on the MFA form."""
    mock_monarch_api.login.side_effect = RequireMFAException("mfa")
    mock_monarch_api.multi_factor_authenticate.side_effect = error

    result = await _submit_credentials(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MFA_CODE: "000000"}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "mfa"
    assert result["errors"] == {"base": "invalid_mfa_code"}


async def test_duplicate_account_aborts(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """The same Monarch account cannot be added twice."""
    MockConfigEntry(
        domain=DOMAIN, version=3, unique_id=MOCK_ACCOUNT_ID, data={CONF_TOKEN: "x"}
    ).add_to_hass(hass)

    result = await _submit_credentials(hass)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_unique_id_falls_back_to_a_digest(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """Without a subscription ID the unique ID is a digest, never the email."""
    mock_monarch_api.get_subscription_details.return_value = {}

    result = await _submit_credentials(hass)

    unique_id = result["result"].unique_id
    assert len(unique_id) == 16
    assert "@" not in unique_id


async def _reauth(hass: HomeAssistant, entry: MockConfigEntry) -> dict:
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], CREDENTIALS
    )


async def test_reauth_replaces_the_token(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """Reauthentication swaps the token and stores nothing else."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        title=MOCK_EMAIL,
        unique_id=MOCK_ACCOUNT_ID,
        data={CONF_TOKEN: "expired"},
    )

    result = await _reauth(hass, entry)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data == {CONF_TOKEN: MOCK_TOKEN}


async def test_reauth_rejects_another_account(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """Credentials for a different Monarch account do not overwrite the entry."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        unique_id="some_other_subscription",
        data={CONF_TOKEN: "expired"},
    )

    result = await _reauth(hass, entry)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_account"
    assert entry.data == {CONF_TOKEN: "expired"}


@pytest.mark.parametrize(
    ("legacy_unique_id", "reason", "token"),
    [
        (MOCK_EMAIL.upper(), "reauth_successful", MOCK_TOKEN),
        ("someone.else@example.com", "wrong_account", "expired"),
    ],
)
async def test_reauth_of_a_migrated_entry_compares_the_email(
    hass: HomeAssistant,
    mock_monarch_api: AsyncMock,
    legacy_unique_id: str,
    reason: str,
    token: str,
) -> None:
    """An entry from before version 3 keeps its email unique ID through reauth."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        unique_id=legacy_unique_id,
        data={CONF_TOKEN: "expired"},
    )

    result = await _reauth(hass, entry)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == reason
    assert entry.data == {CONF_TOKEN: token}
    assert entry.unique_id == legacy_unique_id


def test_schemas() -> None:
    """The forms ask for what the flow needs and no stored secret."""
    assert MonarchConfigFlow.VERSION == 3
    assert {str(k) for k in CREDENTIALS_SCHEMA.schema} == {"email", "password"}
    assert {str(k) for k in MFA_SCHEMA.schema} == {"mfa_code"}
    option_keys = {str(k) for k in _build_options_schema().schema}
    assert {"scan_interval", "timeout"} <= option_keys
