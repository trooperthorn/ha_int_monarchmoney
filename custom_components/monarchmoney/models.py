"""Typed dataclass models for Monarch Money API responses.

Each model provides a ``from_api()`` classmethod that safely parses the raw
JSON dicts returned by the monarchmoney library.  This module is a leaf
dependency and MUST NOT import from any other integration module.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

_LOGGER = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Account models
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class AccountType:
    """Account type (e.g. depository, brokerage)."""

    name: str

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> AccountType:
        return cls(name=data.get("name", ""))


@dataclass(frozen=True, slots=True)
class Institution:
    """Financial institution linked to an account."""

    name: str

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Institution:
        return cls(name=data.get("name", ""))


@dataclass(frozen=True, slots=True)
class Account:
    """A single Monarch Money financial account."""

    id: str
    display_name: str
    display_balance: float
    account_type: AccountType
    institution: Institution
    updated_at: str
    include_in_net_worth: bool
    is_hidden: bool
    is_asset: bool
    subtype: str = ""
    is_manual: bool = False
    deactivated_at: str | None = None
    # The credential is the login Monarch holds for one institution; several
    # accounts can share it. Manual accounts have none.
    credential_id: str = ""
    update_required: bool = False
    disconnected_at: str | None = None
    # Liability details. Monarch returns null for accounts they do not apply to.
    credit_limit: float | None = None
    apr: float | None = None
    interest_rate: float | None = None
    minimum_payment: float | None = None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Account:
        type_data = data.get("type") or {}
        subtype_data = data.get("subtype") or {}
        cred = data.get("credential") or {}
        inst_data = cred.get("institution") or data.get("institution") or {}
        limit = data.get("limit")
        if limit is None:
            limit = data.get("dataProviderCreditLimit")
        return cls(
            id=data.get("id", ""),
            display_name=data.get("displayName", ""),
            display_balance=data.get("displayBalance", 0.0),
            account_type=AccountType.from_api(type_data),
            institution=Institution.from_api(inst_data),
            updated_at=data.get("updatedAt", ""),
            include_in_net_worth=data.get("includeInNetWorth", False),
            is_hidden=data.get("isHidden", False),
            is_asset=data.get("isAsset", True),
            subtype=subtype_data.get("name") or "",
            is_manual=bool(data.get("isManual", False)),
            deactivated_at=data.get("deactivatedAt"),
            credential_id=str(cred.get("id") or ""),
            update_required=bool(cred.get("updateRequired", False)),
            disconnected_at=cred.get("disconnectedFromDataProviderAt"),
            credit_limit=limit,
            apr=data.get("apr"),
            interest_rate=data.get("interestRate"),
            minimum_payment=data.get("minimumPayment"),
        )


# ---------------------------------------------------------------------------
# Category models
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class CategoryGroup:
    """Category group — either 'income' or 'expense'."""

    type: str

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> CategoryGroup:
        return cls(type=data.get("type", ""))


@dataclass(frozen=True, slots=True)
class TransactionCategory:
    """A transaction category with its parent group."""

    name: str
    group: CategoryGroup | None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> TransactionCategory:
        group_data = data.get("group")
        return cls(
            name=data.get("name", ""),
            group=CategoryGroup.from_api(group_data) if group_data else None,
        )


# ---------------------------------------------------------------------------
# Cashflow models
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class CashflowSummary:
    """Monthly cashflow summary figures."""

    savings: float
    sum_income: float
    sum_expense: float
    savings_rate: float

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> CashflowSummary:
        return cls(
            savings=data.get("savings", 0.0),
            sum_income=data.get("sumIncome", 0.0),
            sum_expense=data.get("sumExpense", 0.0),
            savings_rate=data.get("savingsRate", 0.0),
        )


@dataclass(frozen=True, slots=True)
class CashflowByCategory:
    """Cashflow total for a single category."""

    category_name: str
    category_group_type: str
    total: float

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> CashflowByCategory:
        group_by = data.get("groupBy") or {}
        category = group_by.get("category") or {}
        group = category.get("group") or {}
        summary = data.get("summary") or {}
        return cls(
            category_name=category.get("name", ""),
            category_group_type=group.get("type", ""),
            total=summary.get("sum", 0.0),
        )


@dataclass(frozen=True, slots=True)
class CashflowData:
    """Complete cashflow response wrapper."""

    summary: CashflowSummary | None
    by_category: list[CashflowByCategory]

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> CashflowData:
        summary_list = data.get("summary") or []
        summary: CashflowSummary | None = None
        if summary_list:
            inner = summary_list[0].get("summary") or {}
            summary = CashflowSummary.from_api(inner)
        by_cat_raw = data.get("byCategory") or []
        return cls(
            summary=summary,
            by_category=[CashflowByCategory.from_api(item) for item in by_cat_raw],
        )


# ---------------------------------------------------------------------------
# Credit history models
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class CreditScoreSnapshot:
    """A single credit score data point."""

    user_id: str
    score: int
    reported_date: str

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> CreditScoreSnapshot:
        user = data.get("user") or {}
        return cls(
            user_id=user.get("id", ""),
            score=data.get("score", 0),
            reported_date=data.get("reportedDate", ""),
        )


@dataclass(frozen=True, slots=True)
class HouseholdUser:
    """A user in the Monarch household."""

    id: str
    display_name: str

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> HouseholdUser:
        return cls(
            id=data.get("id", ""),
            display_name=data.get("displayName", data.get("name", "")) or "Unknown",
        )


@dataclass(frozen=True, slots=True)
class CreditHistory:
    """Credit history response wrapper."""

    snapshots: list[CreditScoreSnapshot]
    household_users: list[HouseholdUser]

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> CreditHistory:
        snaps_raw = data.get("creditScoreSnapshots") or []
        household = data.get("myHousehold") or {}
        users_raw = household.get("users") or []
        return cls(
            snapshots=[CreditScoreSnapshot.from_api(s) for s in snaps_raw],
            household_users=[HouseholdUser.from_api(u) for u in users_raw],
        )


# ---------------------------------------------------------------------------
# Holdings models
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Security:
    """Security details for a held investment."""

    ticker: str
    name: str
    current_price: float
    type_display: str
    one_day_change_percent: float
    one_day_change_dollars: float

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Security:
        return cls(
            ticker=data.get("ticker", ""),
            name=data.get("name", ""),
            current_price=data.get("currentPrice", 0.0),
            type_display=data.get("typeDisplay", ""),
            one_day_change_percent=data.get("oneDayChangePercent", 0.0),
            one_day_change_dollars=data.get("oneDayChangeDollars", 0.0),
        )


@dataclass(frozen=True, slots=True)
class Holding:
    """A single investment holding."""

    id: str
    total_value: float
    quantity: float
    basis: float
    security: Security

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Holding | None:
        """Return a Holding or None when required security data is missing."""
        sec_data = data.get("security")
        if not sec_data:
            return None
        return cls(
            id=data.get("id", ""),
            total_value=data.get("totalValue", 0.0),
            quantity=data.get("quantity", 0.0),
            basis=data.get("basis", 0.0),
            security=Security.from_api(sec_data),
        )


@dataclass(frozen=True, slots=True)
class AccountHoldings:
    """Holdings for a single brokerage account."""

    account: Account
    holdings: list[Holding]

    @classmethod
    def from_api(
        cls, account: Account | dict[str, Any], holdings_data: dict[str, Any]
    ) -> AccountHoldings:
        """Build from an Account object (or raw dict) and holdings response."""
        account_obj = account if isinstance(account, Account) else Account.from_api(account)
        portfolio = holdings_data.get("portfolio") or {}
        agg = portfolio.get("aggregateHoldings") or {}
        edges = agg.get("edges") or []
        holdings: list[Holding] = []
        for edge in edges:
            node = edge.get("node") or {}
            # Some account types (e.g. 401k mutual funds) return security=None
            # but embed the security details inside a nested "holdings" list.
            if not node.get("security"):
                _LOGGER.debug(
                    "Holding has no security object; reading the nested holding"
                )
                nested = (node.get("holdings") or [{}])[0]
                if nested:
                    node = {
                        **node,
                        "security": {
                            "ticker": nested.get("ticker") or "",
                            "name": nested.get("name") or "",
                            "currentPrice": nested.get("closingPrice", 0.0),
                            "typeDisplay": nested.get("typeDisplay", ""),
                            "oneDayChangePercent": 0.0,
                            "oneDayChangeDollars": 0.0,
                        },
                    }
                    # The aggregate totalValue is computed from the security's
                    # closing price, which lags 1-2 days for non-listed funds
                    # (CITs). When this is the account's only holding, the
                    # account's synced balance is the fresher number Monarch
                    # itself displays — prefer it.
                    if len(edges) == 1 and account_obj.display_balance:
                        balance = account_obj.display_balance
                        quantity = node.get("quantity") or 0.0
                        _LOGGER.debug(
                            "Single nested holding: using the account balance "
                            "as its total value"
                        )
                        node = {**node, "totalValue": balance}
                        if quantity > 0:
                            node["security"] = {
                                **node["security"],
                                "currentPrice": balance / quantity,
                            }
            holding = Holding.from_api(node)
            if holding is not None:
                holdings.append(holding)
        return cls(
            account=account_obj,
            holdings=holdings,
        )


# ---------------------------------------------------------------------------
# Recurring transaction models
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class RecurringTransaction:
    """A single recurring transaction item."""

    date: str
    amount: float
    merchant_name: str
    frequency: str
    category_name: str
    account_name: str

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> RecurringTransaction | None:
        """Return a RecurringTransaction or None when date is missing."""
        date_str = data.get("date")
        if not date_str:
            return None
        stream = data.get("stream") or {}
        merchant = stream.get("merchant") or {}
        category = data.get("category") or {}
        account = data.get("account") or {}
        return cls(
            date=date_str,
            amount=data.get("amount", 0.0),
            merchant_name=merchant.get("name") or "Unknown",
            frequency=stream.get("frequency", ""),
            category_name=category.get("name", ""),
            account_name=account.get("displayName", ""),
        )


# ---------------------------------------------------------------------------
# Budget models
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class BudgetAmounts:
    """Planned, actual and remaining amounts for one month.

    Monarch reports expenses as positive numbers and remaining as planned
    minus actual, so an overspent budget has a negative remaining amount.
    """

    planned: float | None
    actual: float | None
    remaining: float | None

    @classmethod
    def from_api(
        cls, data: dict[str, Any] | None, planned_key: str = "plannedAmount"
    ) -> BudgetAmounts | None:
        if not data:
            return None
        return cls(
            planned=data.get(planned_key),
            actual=data.get("actualAmount"),
            remaining=data.get("remainingAmount"),
        )


@dataclass(frozen=True, slots=True)
class BudgetLine:
    """The budget for one category, or for one group budgeted as a whole."""

    id: str
    name: str
    group_name: str
    group_type: str
    is_group: bool
    amounts: BudgetAmounts


def _amounts_for_month(
    monthly: list[dict[str, Any]] | None, month: str
) -> BudgetAmounts | None:
    for item in monthly or []:
        if item.get("month") == month:
            return BudgetAmounts.from_api(item, "plannedCashFlowAmount")
    return None


@dataclass(frozen=True, slots=True)
class BudgetData:
    """Budget totals and budgeted lines for a single month."""

    month: str
    income: BudgetAmounts | None
    expenses: BudgetAmounts | None
    fixed_expenses: BudgetAmounts | None
    flexible_expenses: BudgetAmounts | None
    non_monthly_expenses: BudgetAmounts | None
    lines: list[BudgetLine]

    @classmethod
    def from_api(cls, data: dict[str, Any], month: str) -> BudgetData:
        """Parse a get_budgets response; month is the first day, YYYY-MM-01.

        Only lines with a planned amount are kept. Monarch returns a row for
        every category, and most households budget a fraction of them.
        """
        budget = data.get("budgetData") or {}
        totals: dict[str, Any] = next(
            (t for t in budget.get("totalsByMonth") or [] if t.get("month") == month),
            {},
        )

        groups: dict[str, dict[str, Any]] = {}
        categories: dict[str, tuple[str, dict[str, Any]]] = {}
        for group in data.get("categoryGroups") or []:
            group_id = str(group.get("id") or "")
            groups[group_id] = group
            for category in group.get("categories") or []:
                categories[str(category.get("id") or "")] = (
                    category.get("name") or "",
                    group,
                )

        lines: list[BudgetLine] = []
        for row in budget.get("monthlyAmountsByCategory") or []:
            category_id = str((row.get("category") or {}).get("id") or "")
            amounts = _amounts_for_month(row.get("monthlyAmounts"), month)
            if not category_id or category_id not in categories:
                continue
            if amounts is None or not amounts.planned:
                continue
            name, group = categories[category_id]
            lines.append(
                BudgetLine(
                    id=category_id,
                    name=name,
                    group_name=group.get("name") or "",
                    group_type=group.get("type") or "",
                    is_group=False,
                    amounts=amounts,
                )
            )
        for row in budget.get("monthlyAmountsByCategoryGroup") or []:
            group_id = str((row.get("categoryGroup") or {}).get("id") or "")
            group = groups.get(group_id)
            amounts = _amounts_for_month(row.get("monthlyAmounts"), month)
            if not group or not group.get("groupLevelBudgetingEnabled"):
                continue
            if amounts is None or not amounts.planned:
                continue
            lines.append(
                BudgetLine(
                    id=group_id,
                    name=group.get("name") or "",
                    group_name=group.get("name") or "",
                    group_type=group.get("type") or "",
                    is_group=True,
                    amounts=amounts,
                )
            )

        return cls(
            month=month,
            income=BudgetAmounts.from_api(totals.get("totalIncome")),
            expenses=BudgetAmounts.from_api(totals.get("totalExpenses")),
            fixed_expenses=BudgetAmounts.from_api(totals.get("totalFixedExpenses")),
            flexible_expenses=BudgetAmounts.from_api(
                totals.get("totalFlexibleExpenses")
            ),
            non_monthly_expenses=BudgetAmounts.from_api(
                totals.get("totalNonMonthlyExpenses")
            ),
            lines=lines,
        )


# ---------------------------------------------------------------------------
# Top-level data container (mutable — built incrementally by coordinator)
# ---------------------------------------------------------------------------

def _optional_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@dataclass
class SavingsGoal:
    """One Monarch savings goal that is not archived."""

    id: str
    name: str
    status: str | None = None
    balance: float | None = None
    target_amount: float | None = None
    target_date: str | None = None
    planned_monthly_contribution: float | None = None
    forecasted_completion_date: str | None = None
    months_until_completion: int | None = None

    @property
    def progress_percent(self) -> float | None:
        """Balance as a share of the target, or None without a target."""
        if self.balance is None or not self.target_amount:
            return None
        return round(self.balance / self.target_amount * 100, 1)

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> SavingsGoal | None:
        """Parse one savingsGoals item; archived or unidentified goals give None."""
        goal_id = data.get("id")
        if goal_id is None or data.get("archivedAt") or data.get("status") == "archived":
            return None
        months = data.get("estimatedMonthsUntilCompletion")
        return cls(
            id=str(goal_id),
            name=data.get("name") or "Goal",
            status=data.get("status"),
            balance=_optional_float(data.get("currentBalance")),
            target_amount=_optional_float(data.get("targetAmount")),
            target_date=data.get("targetDate"),
            planned_monthly_contribution=_optional_float(
                data.get("plannedMonthlyContribution")
            ),
            forecasted_completion_date=data.get("forecastedCompletionDate"),
            months_until_completion=months if isinstance(months, int) else None,
        )


@dataclass
class Transaction:
    """One transaction, reduced to what an automation needs."""

    id: str
    date: str | None = None
    amount: float | None = None
    merchant: str | None = None
    category: str | None = None
    account: str | None = None
    pending: bool = False

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Transaction | None:
        """Parse one allTransactions result; an item without an ID gives None."""
        if data.get("id") is None:
            return None
        return cls(
            id=str(data["id"]),
            date=data.get("date"),
            amount=_optional_float(data.get("amount")),
            merchant=(data.get("merchant") or {}).get("name"),
            category=(data.get("category") or {}).get("name"),
            account=(data.get("account") or {}).get("displayName"),
            pending=bool(data.get("pending")),
        )

    @classmethod
    def list_from_api(cls, data: dict[str, Any]) -> list[Transaction]:
        """Parse a get_transactions response."""
        results = (data.get("allTransactions") or {}).get("results") or []
        return [t for item in results if (t := cls.from_api(item)) is not None]

    def as_dict(self) -> dict[str, Any]:
        """Return the transaction as service response or event data."""
        return {
            "id": self.id,
            "date": self.date,
            "amount": self.amount,
            "merchant": self.merchant,
            "category": self.category,
            "account": self.account,
            "pending": self.pending,
        }


@dataclass
class MonarchData:
    """Aggregated data fetched by the update coordinator.

    This is the only mutable dataclass; the coordinator populates each field
    as API calls complete.
    """

    accounts: list[Account] = field(default_factory=list)
    categories: list[TransactionCategory] = field(default_factory=list)
    cashflow: CashflowData | None = None
    credit_history: CreditHistory | None = None
    holdings: list[AccountHoldings] = field(default_factory=list)
    recurring: list[RecurringTransaction] = field(default_factory=list)
    budgets: BudgetData | None = None
    # None until a savings goals call has succeeded.
    goals: list[SavingsGoal] | None = None
    # Newest first. None until a transactions call has succeeded.
    transactions: list[Transaction] | None = None
