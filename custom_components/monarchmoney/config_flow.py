"""Config flow for Monarch Money integration."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from aiohttp import ClientError
from gql.transport.exceptions import TransportError
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, CONF_SCAN_INTERVAL
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from monarchmoney import (
    CaptchaRequiredException,
    LoginFailedException,
    MonarchMoney,
    RequireMFAException,
)

from .const import (
    CONF_ENABLE_ACCOUNTS,
    CONF_ENABLE_AGGREGATED_HOLDINGS,
    CONF_ENABLE_BUDGETS,
    CONF_ENABLE_CREDIT_SCORE,
    CONF_ENABLE_GOALS,
    CONF_ENABLE_HOLDINGS,
    CONF_ENABLE_RECURRING,
    CONF_ENABLE_TRANSACTIONS,
    CONF_MFA_CODE,
    CONF_TIMEOUT,
    CONF_TOKEN,
    CONF_TRANSACTIONS_COUNT,
    CONF_TRANSACTIONS_MIN_AMOUNT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_TIMEOUT,
    DEFAULT_TRANSACTIONS_COUNT,
    DEFAULT_TRANSACTIONS_MIN_AMOUNT,
    DOMAIN,
    MAX_TRANSACTIONS_COUNT,
    VALUES_SCAN_INTERVAL,
    VALUES_TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)

CREDENTIALS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_EMAIL): str,
        vol.Required(CONF_PASSWORD): str,
    }
)

MFA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_MFA_CODE): str,
    }
)

# Everything a login attempt can raise that the flow turns into a form error.
_LOGIN_ERRORS = (LoginFailedException, TransportError, ClientError, TimeoutError, OSError)


def _error_key(exc: Exception, *, mfa_step: bool) -> str:
    """Map a login failure to a translation key under config.error."""
    if isinstance(exc, CaptchaRequiredException):
        return "captcha_required"
    if isinstance(exc, LoginFailedException):
        # The library reports HTTP 429 only through the message text.
        message = str(exc).lower()
        if "429" in message or "too many requests" in message:
            return "rate_limited"
        return "invalid_mfa_code" if mfa_step else "invalid_auth"
    return "cannot_connect"


def _legacy_unique_id(unique_id: str | None) -> bool:
    """Return True for an entry created before version 3, keyed by email."""
    return unique_id is not None and "@" in unique_id


SCAN_INTERVAL_SELECTOR = SelectSelector(
    SelectSelectorConfig(
        options=[
            SelectOptionDict(value=str(k), label=v)
            for k, v in VALUES_SCAN_INTERVAL.items()
        ],
        mode=SelectSelectorMode.DROPDOWN,
    )
)

TIMEOUT_SELECTOR = SelectSelector(
    SelectSelectorConfig(
        options=[
            SelectOptionDict(value=str(k), label=v)
            for k, v in VALUES_TIMEOUT.items()
        ],
        mode=SelectSelectorMode.DROPDOWN,
    )
)


def _build_options_schema(
    scan_interval: int = DEFAULT_SCAN_INTERVAL,
    timeout: int = DEFAULT_TIMEOUT,
    enable_accounts: bool = True,
    enable_credit_score: bool = False,
    enable_holdings: bool = False,
    enable_aggregated_holdings: bool = False,
    enable_recurring: bool = False,
    enable_budgets: bool = False,
    enable_goals: bool = False,
    enable_transactions: bool = False,
    transactions_count: int = DEFAULT_TRANSACTIONS_COUNT,
    transactions_min_amount: float = DEFAULT_TRANSACTIONS_MIN_AMOUNT,
) -> vol.Schema:
    """Build options schema with current values as defaults."""
    return vol.Schema(
        {
            vol.Required(
                CONF_SCAN_INTERVAL, default=str(scan_interval)
            ): SCAN_INTERVAL_SELECTOR,
            vol.Required(
                CONF_TIMEOUT, default=str(timeout)
            ): TIMEOUT_SELECTOR,
            vol.Optional(
                CONF_ENABLE_ACCOUNTS, default=enable_accounts
            ): bool,
            vol.Optional(
                CONF_ENABLE_CREDIT_SCORE, default=enable_credit_score
            ): bool,
            vol.Optional(
                CONF_ENABLE_HOLDINGS, default=enable_holdings
            ): bool,
            vol.Optional(
                CONF_ENABLE_AGGREGATED_HOLDINGS, default=enable_aggregated_holdings
            ): bool,
            vol.Optional(
                CONF_ENABLE_RECURRING, default=enable_recurring
            ): bool,
            vol.Optional(
                CONF_ENABLE_BUDGETS, default=enable_budgets
            ): bool,
            vol.Optional(CONF_ENABLE_GOALS, default=enable_goals): bool,
            vol.Optional(
                CONF_ENABLE_TRANSACTIONS, default=enable_transactions
            ): bool,
            vol.Optional(
                CONF_TRANSACTIONS_COUNT, default=transactions_count
            ): NumberSelector(
                NumberSelectorConfig(
                    min=1,
                    max=MAX_TRANSACTIONS_COUNT,
                    step=1,
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Optional(
                CONF_TRANSACTIONS_MIN_AMOUNT, default=transactions_min_amount
            ): NumberSelector(
                NumberSelectorConfig(min=0, step="any", mode=NumberSelectorMode.BOX)
            ),
        }
    )


class MonarchConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Monarch Money.

    The password and the MFA code live only on this flow object while the
    flow is open. The config entry stores the session token and nothing else.
    """

    VERSION = 3

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._email: str | None = None
        self._password: str | None = None

    async def _async_login(self, mfa_code: str | None) -> tuple[str, str]:
        """Log in and return the session token and the account's unique ID."""
        assert self._email is not None
        assert self._password is not None
        api = MonarchMoney()
        if mfa_code is None:
            # Both flags off: the library must not read or write its
            # pickle session file inside the Home Assistant config directory.
            await api.login(
                email=self._email,
                password=self._password,
                use_saved_session=False,
                save_session=False,
            )
        else:
            await api.multi_factor_authenticate(
                self._email, self._password, mfa_code.strip()
            )
        if not api.token:
            raise LoginFailedException("Login returned no token")

        details = await api.get_subscription_details()
        account_id = (details.get("subscription") or {}).get("id")
        if not account_id:
            # Fall back to a digest so the email itself never becomes part of
            # an entity unique ID.
            digest = hashlib.sha256(self._email.strip().lower().encode())
            account_id = digest.hexdigest()[:16]
        return api.token, str(account_id)

    async def _async_finish(self, token: str, account_id: str) -> ConfigFlowResult:
        """Create the entry, or update the one being reauthenticated."""
        assert self._email is not None
        email = self._email
        self._password = None

        if self.source == SOURCE_REAUTH:
            entry = self._get_reauth_entry()
            if _legacy_unique_id(entry.unique_id):
                # Entries from before version 3 keep their email-based ID so
                # their entities survive; compare on the email instead.
                assert entry.unique_id is not None
                if entry.unique_id.lower() != email.strip().lower():
                    return self.async_abort(reason="wrong_account")
            else:
                await self.async_set_unique_id(account_id)
                self._abort_if_unique_id_mismatch(reason="wrong_account")
            return self.async_update_reload_and_abort(
                entry, data={CONF_TOKEN: token}
            )

        await self.async_set_unique_id(account_id)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=email, data={CONF_TOKEN: token})

    async def _async_step_credentials(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Ask for email and password; shared by the user and reauth steps."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._email = user_input[CONF_EMAIL]
            self._password = user_input[CONF_PASSWORD]
            try:
                token, account_id = await self._async_login(None)
            except RequireMFAException:
                return await self.async_step_mfa()
            except _LOGIN_ERRORS as exc:
                _LOGGER.warning("Monarch login failed: %s", type(exc).__name__)
                errors["base"] = _error_key(exc, mfa_step=False)
            else:
                return await self._async_finish(token, account_id)

        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(
                CREDENTIALS_SCHEMA, {CONF_EMAIL: self._email}
            ),
            errors=errors,
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        return await self._async_step_credentials("user", user_input)

    async def async_step_mfa(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a one-time MFA code."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                token, account_id = await self._async_login(user_input[CONF_MFA_CODE])
            except RequireMFAException:
                errors["base"] = "invalid_mfa_code"
            except _LOGIN_ERRORS as exc:
                _LOGGER.warning("Monarch MFA login failed: %s", type(exc).__name__)
                errors["base"] = _error_key(exc, mfa_step=True)
            else:
                return await self._async_finish(token, account_id)

        return self.async_show_form(
            step_id="mfa", data_schema=MFA_SCHEMA, errors=errors
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start reauthentication after the stored token stopped working."""
        entry = self._get_reauth_entry()
        # The entry title is the email unless the user renamed the entry; it
        # is only a suggestion in the form.
        if "@" in entry.title:
            self._email = entry.title
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the credentials again."""
        return await self._async_step_credentials("reauth_confirm", user_input)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowWithReload:
        """Define the config flow to handle options."""
        return MonarchOptionsFlowHandler()


class MonarchOptionsFlowHandler(OptionsFlowWithReload):
    """Handle Monarch Money options; the entry reloads when they change."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            # SelectSelector returns strings; convert back to int for storage
            user_input[CONF_SCAN_INTERVAL] = int(user_input[CONF_SCAN_INTERVAL])
            user_input[CONF_TIMEOUT] = int(user_input[CONF_TIMEOUT])
            # NumberSelector returns a float
            user_input[CONF_TRANSACTIONS_COUNT] = int(
                user_input.get(CONF_TRANSACTIONS_COUNT, DEFAULT_TRANSACTIONS_COUNT)
            )
            return self.async_create_entry(title="", data=user_input)

        opts = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=_build_options_schema(
                scan_interval=int(opts.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
                timeout=int(opts.get(CONF_TIMEOUT, DEFAULT_TIMEOUT)),
                enable_accounts=opts.get(CONF_ENABLE_ACCOUNTS, True),
                enable_credit_score=opts.get(CONF_ENABLE_CREDIT_SCORE, False),
                enable_holdings=opts.get(CONF_ENABLE_HOLDINGS, False),
                enable_aggregated_holdings=opts.get(CONF_ENABLE_AGGREGATED_HOLDINGS, False),
                enable_recurring=opts.get(CONF_ENABLE_RECURRING, False),
                enable_budgets=opts.get(CONF_ENABLE_BUDGETS, False),
                enable_goals=opts.get(CONF_ENABLE_GOALS, False),
                enable_transactions=opts.get(CONF_ENABLE_TRANSACTIONS, False),
                transactions_count=int(
                    opts.get(CONF_TRANSACTIONS_COUNT, DEFAULT_TRANSACTIONS_COUNT)
                ),
                transactions_min_amount=float(
                    opts.get(
                        CONF_TRANSACTIONS_MIN_AMOUNT, DEFAULT_TRANSACTIONS_MIN_AMOUNT
                    )
                ),
            ),
        )
