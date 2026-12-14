"""Update coordinator for Monarch Money integration."""

import asyncio
import calendar as cal_module
import logging
from datetime import date, timedelta
from typing import Any

from aiohttp import ClientError
from gql import gql
from gql.transport.exceptions import (
    TransportConnectionFailed,
    TransportError,
    TransportServerError,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_SCAN_INTERVAL, CONF_TIMEOUT
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
    UpdateFailedUnreachable,
)
from homeassistant.util import dt as dt_util

from monarchmoney import LoginFailedException, MonarchMoney, RequireMFAException

from .const import (
    CONF_ENABLE_AGGREGATED_HOLDINGS,
    CONF_ENABLE_BUDGETS,
    CONF_ENABLE_CREDIT_SCORE,
    CONF_ENABLE_GOALS,
    CONF_ENABLE_HOLDINGS,
    CONF_ENABLE_RECURRING,
    CONF_ENABLE_TRANSACTIONS,
    CONF_TOKEN,
    CONF_TRANSACTIONS_COUNT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_TIMEOUT,
    DEFAULT_TRANSACTIONS_COUNT,
    DOMAIN,
)
from .models import (
    Account,
    AccountHoldings,
    BudgetData,
    CashflowData,
    CreditHistory,
    MonarchData,
    RecurringTransaction,
    SavingsGoal,
    Transaction,
    TransactionCategory,
)

# Log messages in this integration never include API payloads, account names,
# balances, or exception text. Exception text from the API client can quote
# the response body, so failures are logged by exception class only.
_LOGGER = logging.getLogger(__name__)

type MonarchConfigEntry = ConfigEntry[MonarchCoordinator]

# HTTP statuses from the GraphQL endpoint that mean the token is no longer
# accepted. The only fix is a new login, which needs the user.
_AUTH_STATUS_CODES = frozenset({401, 403})


# The library gained get_savings_goals in 1.7.0, which cannot be installed
# beside Home Assistant 2026.12 (graphql-core constraint). This is that query
# cut down to the fields the sensors use, sent through the library's client.
SAVINGS_GOALS_OPERATION = "Common_SavingsGoals"
SAVINGS_GOALS_QUERY = gql(
    """
    query Common_SavingsGoals {
      savingsGoals {
        id
        name
        status
        archivedAt
        currentBalance
        targetAmount
        targetDate
        plannedMonthlyContribution
        forecastedCompletionDate
        estimatedMonthsUntilCompletion
      }
    }
    """
)


class MonarchCoordinator(DataUpdateCoordinator[MonarchData]):
    """Monarch Money data update coordinator.

    The coordinator holds a session token and nothing that could mint a new
    one. When Monarch rejects the token it raises ConfigEntryAuthFailed and
    Home Assistant asks the user to log in again.
    """

    config_entry: MonarchConfigEntry

    def __init__(self, hass: HomeAssistant, config_entry: MonarchConfigEntry) -> None:
        """Initialize the coordinator."""
        self._api = MonarchMoney(token=config_entry.data[CONF_TOKEN])

        options = config_entry.options
        scan_interval: int = options.get(
            CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
        )
        self._timeout: int = options.get(CONF_TIMEOUT, DEFAULT_TIMEOUT)

        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(minutes=scan_interval),
            config_entry=config_entry,
        )

    @property
    def api(self) -> MonarchMoney:
        """Return the API client."""
        return self._api

    async def _fetch_api_data(self) -> MonarchData:
        """Fetch all data sets from the Monarch API."""
        data = MonarchData()
        options = self.config_entry.options

        # Core data (always fetched in parallel)
        accounts_raw, categories_raw, cashflow_raw = await asyncio.gather(
            self._api.get_accounts(),
            self._api.get_transaction_categories(),
            self._api.get_cashflow(),
        )

        data.accounts = [
            Account.from_api(a) for a in accounts_raw.get("accounts") or []
        ]
        data.categories = [
            TransactionCategory.from_api(c)
            for c in categories_raw.get("categories") or []
        ]
        data.cashflow = CashflowData.from_api(cashflow_raw or {})
        _LOGGER.debug(
            "Fetched %d accounts, %d categories from API",
            len(data.accounts),
            len(data.categories),
        )

        # Optional data groups (only if enabled)
        optional_tasks: dict[str, Any] = {}

        if options.get(CONF_ENABLE_CREDIT_SCORE, False):
            optional_tasks["credit_history"] = self._api.get_credit_history()

        if options.get(CONF_ENABLE_RECURRING, False):
            today = date.today()
            start = today.replace(day=1)
            # End of next month
            if today.month == 12:
                next_month = today.replace(year=today.year + 1, month=1, day=1)
            else:
                next_month = today.replace(month=today.month + 1, day=1)
            _, last_day = cal_module.monthrange(next_month.year, next_month.month)
            end = next_month.replace(day=last_day)
            optional_tasks["recurring"] = self._api.get_recurring_transactions(
                start_date=start.strftime("%Y-%m-%d"),
                end_date=end.strftime("%Y-%m-%d"),
            )

        budget_month = dt_util.now().date().replace(day=1)
        if options.get(CONF_ENABLE_BUDGETS, False):
            _, last_day = cal_module.monthrange(budget_month.year, budget_month.month)
            optional_tasks["budgets"] = self._api.get_budgets(
                start_date=budget_month.isoformat(),
                end_date=budget_month.replace(day=last_day).isoformat(),
                use_v2_goals=False,
            )

        if options.get(CONF_ENABLE_GOALS, False):
            optional_tasks["goals"] = self._api.gql_call(
                operation=SAVINGS_GOALS_OPERATION,
                graphql_query=SAVINGS_GOALS_QUERY,
            )

        if options.get(CONF_ENABLE_TRANSACTIONS, False):
            optional_tasks["transactions"] = self._api.get_transactions(
                limit=int(
                    options.get(CONF_TRANSACTIONS_COUNT, DEFAULT_TRANSACTIONS_COUNT)
                )
            )

        if optional_tasks:
            keys = list(optional_tasks.keys())
            results = await asyncio.gather(
                *optional_tasks.values(), return_exceptions=True
            )
            for key, result in zip(keys, results, strict=True):
                if isinstance(result, Exception):
                    _LOGGER.error("Failed to fetch %s: %s", key, type(result).__name__)
                elif key == "credit_history":
                    data.credit_history = CreditHistory.from_api(result)
                elif key == "transactions":
                    data.transactions = Transaction.list_from_api(result)
                elif key == "goals":
                    data.goals = [
                        goal
                        for item in result.get("savingsGoals") or []
                        if (goal := SavingsGoal.from_api(item)) is not None
                    ]
                elif key == "budgets":
                    data.budgets = BudgetData.from_api(
                        result, budget_month.isoformat()
                    )
                elif key == "recurring":
                    items = result.get("recurringTransactionItems") or []
                    data.recurring = [
                        r
                        for i in items
                        if (r := RecurringTransaction.from_api(i)) is not None
                    ]

        # Holdings: one call per brokerage account (opt-in)
        if options.get(CONF_ENABLE_HOLDINGS, False) or options.get(
            CONF_ENABLE_AGGREGATED_HOLDINGS, False
        ):
            brokerage_accounts = [
                a
                for a in data.accounts
                if a.account_type.name == "brokerage" and not a.is_hidden
            ]
            if brokerage_accounts:
                holdings_results = await asyncio.gather(
                    *(
                        self._api.get_account_holdings(int(a.id))
                        for a in brokerage_accounts
                    ),
                    return_exceptions=True,
                )
                for account, result in zip(brokerage_accounts, holdings_results, strict=True):
                    if isinstance(result, Exception):
                        _LOGGER.error(
                            "Failed to fetch holdings for a brokerage account: %s",
                            type(result).__name__,
                        )
                    else:
                        acct_holdings = AccountHoldings.from_api(account, result)
                        data.holdings.append(acct_holdings)
                        _LOGGER.debug(
                            "Parsed %d holdings for a brokerage account",
                            len(acct_holdings.holdings),
                        )
                _LOGGER.debug(
                    "Fetched holdings for %d brokerage accounts",
                    len(data.holdings),
                )

        return data

    async def async_fetch_transactions(self, **kwargs: Any) -> dict[str, Any]:
        """Fetch transactions on demand, under the configured timeout."""
        async with asyncio.timeout(self._timeout):
            return await self._api.get_transactions(**kwargs)

    async def _async_update_data(self) -> MonarchData:
        """Fetch data from the API, classifying failures by exception type."""
        try:
            async with asyncio.timeout(self._timeout):
                return await self._fetch_api_data()
        except (LoginFailedException, RequireMFAException) as err:
            raise ConfigEntryAuthFailed(
                "Monarch rejected the stored session; log in again"
            ) from err
        except TransportServerError as err:
            if err.code in _AUTH_STATUS_CODES:
                raise ConfigEntryAuthFailed(
                    "Monarch rejected the stored session; log in again"
                ) from err
            raise UpdateFailed(f"Monarch API returned HTTP {err.code}") from err
        except (TimeoutError, ClientError, TransportConnectionFailed) as err:
            raise UpdateFailedUnreachable(
                f"Cannot reach Monarch: {type(err).__name__}"
            ) from err
        except TransportError as err:
            raise UpdateFailed(
                f"Monarch API request failed: {type(err).__name__}"
            ) from err
