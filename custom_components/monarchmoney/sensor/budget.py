"""Budget sensors for Monarch Money (current month)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ..const import DOMAIN
from ..models import BudgetAmounts, BudgetData, BudgetLine
from ..update_coordinator import MonarchCoordinator
from .base import MonarchSensorEntity

BUDGET_UNIQUE_ID_PART = "budget_"


def _amount_attributes(amounts: BudgetAmounts | None) -> dict[str, Any]:
    if amounts is None:
        return {}
    return {
        "planned": amounts.planned,
        "actual": amounts.actual,
        "remaining": amounts.remaining,
    }


@dataclass(frozen=True)
class BudgetTotalDescription:
    """One total sensor: which amounts it reads and which one is its state."""

    key: str
    name: str
    icon: str
    amounts: Callable[[BudgetData], BudgetAmounts | None]
    value: Callable[[BudgetAmounts], float | None]


BUDGET_TOTALS: tuple[BudgetTotalDescription, ...] = (
    BudgetTotalDescription(
        "expenses_remaining",
        "Budget Expenses Remaining",
        "mdi:cash-clock",
        lambda b: b.expenses,
        lambda a: a.remaining,
    ),
    BudgetTotalDescription(
        "expenses_actual",
        "Budget Expenses Actual",
        "mdi:cash-minus",
        lambda b: b.expenses,
        lambda a: a.actual,
    ),
    BudgetTotalDescription(
        "expenses_planned",
        "Budget Expenses Planned",
        "mdi:cash-edit",
        lambda b: b.expenses,
        lambda a: a.planned,
    ),
    BudgetTotalDescription(
        "income_actual",
        "Budget Income Actual",
        "mdi:cash-plus",
        lambda b: b.income,
        lambda a: a.actual,
    ),
)


class MonarchBudgetTotalSensor(MonarchSensorEntity):
    """A household budget total for the current month."""

    def __init__(
        self,
        coordinator: MonarchCoordinator,
        description: BudgetTotalDescription,
        unique_id: str,
    ) -> None:
        """Initialize the total sensor."""
        super().__init__(coordinator, unique_id)
        self._description = description
        self._attr_name = description.name
        self._attr_unique_id = (
            f"{DOMAIN}_{unique_id}_{BUDGET_UNIQUE_ID_PART}{description.key}"
        )
        self._attr_icon = description.icon

    @property
    def _amounts(self) -> BudgetAmounts | None:
        data = self.coordinator.data
        if not data or not data.budgets:
            return None
        return self._description.amounts(data.budgets)

    @property
    def available(self) -> bool:
        """Unavailable when Monarch returned no totals for the month."""
        return super().available and self._amounts is not None

    @property
    def native_value(self) -> float | None:
        """Return the amount this sensor tracks."""
        amounts = self._amounts
        return self._description.value(amounts) if amounts else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the month and the three amounts behind the state."""
        data = self.coordinator.data
        if not data or not data.budgets:
            return {}
        budgets = data.budgets
        attrs: dict[str, Any] = {"month": budgets.month}
        attrs.update(_amount_attributes(self._amounts))
        if self._description.key == "expenses_remaining":
            attrs["fixed"] = _amount_attributes(budgets.fixed_expenses)
            attrs["flexible"] = _amount_attributes(budgets.flexible_expenses)
            attrs["non_monthly"] = _amount_attributes(budgets.non_monthly_expenses)
        return attrs


def budget_line_key(line: BudgetLine) -> str:
    """Return the part of the unique ID that identifies a budget line."""
    return f"{'group' if line.is_group else 'category'}_{line.id}"


class MonarchBudgetLineSensor(MonarchSensorEntity):
    """Remaining budget this month for one category or category group.

    Negative when the budget is overspent.
    """

    _attr_icon = "mdi:chart-donut-variant"

    def __init__(
        self, coordinator: MonarchCoordinator, line: BudgetLine, unique_id: str
    ) -> None:
        """Initialize the budget line sensor."""
        super().__init__(coordinator, unique_id)
        self._key = budget_line_key(line)
        self._attr_name = f"Budget {line.name}"
        self._attr_unique_id = (
            f"{DOMAIN}_{unique_id}_{BUDGET_UNIQUE_ID_PART}{self._key}"
        )

    @property
    def _line(self) -> BudgetLine | None:
        data = self.coordinator.data
        if not data or not data.budgets:
            return None
        for line in data.budgets.lines:
            if budget_line_key(line) == self._key:
                return line
        return None

    @property
    def available(self) -> bool:
        """Unavailable while the category has no planned amount this month."""
        return super().available and self._line is not None

    @property
    def native_value(self) -> float | None:
        """Return the remaining amount."""
        line = self._line
        return line.amounts.remaining if line else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the month, the amounts and the group the line belongs to."""
        line = self._line
        data = self.coordinator.data
        if line is None or not data or not data.budgets:
            return {}
        return {
            "month": data.budgets.month,
            **_amount_attributes(line.amounts),
            "group": line.group_name,
            "group_type": line.group_type,
        }
