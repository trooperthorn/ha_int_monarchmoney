"""Tests for the budget model and the budget sensors."""

from __future__ import annotations

import calendar
import copy
from unittest.mock import AsyncMock

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry

from custom_components.monarchmoney.const import (
    CONF_ENABLE_BUDGETS,
    CONF_TOKEN,
    DOMAIN,
)
from custom_components.monarchmoney.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.monarchmoney.models import BudgetData

from .const import MOCK_ACCOUNT_ID, MOCK_TOKEN

MONTH = "2026-12-01"
OTHER_MONTH = "2026-11-01"


def _monthly(month: str, planned: float, actual: float) -> dict:
    return {
        "month": month,
        "plannedCashFlowAmount": planned,
        "plannedSetAsideAmount": 0.0,
        "actualAmount": actual,
        "remainingAmount": planned - actual,
        "previousMonthRolloverAmount": None,
        "rolloverType": None,
    }


def _totals(planned: float, actual: float) -> dict:
    return {
        "plannedAmount": planned,
        "actualAmount": actual,
        "remainingAmount": planned - actual,
        "previousMonthRolloverAmount": 0.0,
    }


def budgets_response(month: str = MONTH) -> dict:
    """Build a get_budgets response in the shape the library's fixture has."""
    return {
        "budgetSystem": "groups_and_categories",
        "budgetData": {
            "monthlyAmountsByCategory": [
                {
                    "category": {"id": "10"},
                    "monthlyAmounts": [
                        _monthly(OTHER_MONTH, 999.0, 1.0),
                        _monthly(month, 600.0, 450.5),
                    ],
                },
                {
                    "category": {"id": "11"},
                    "monthlyAmounts": [_monthly(month, 200.0, 260.0)],
                },
                # No planned amount: not budgeted, so no sensor.
                {
                    "category": {"id": "12"},
                    "monthlyAmounts": [_monthly(month, 0.0, 75.0)],
                },
                # Unknown category ID: skipped.
                {
                    "category": {"id": "999"},
                    "monthlyAmounts": [_monthly(month, 50.0, 0.0)],
                },
            ],
            "monthlyAmountsByCategoryGroup": [
                {
                    "categoryGroup": {"id": "2"},
                    "monthlyAmounts": [_monthly(month, 300.0, 120.0)],
                },
                # Group without group-level budgeting: its categories carry it.
                {
                    "categoryGroup": {"id": "1"},
                    "monthlyAmounts": [_monthly(month, 800.0, 710.5)],
                },
            ],
            "totalsByMonth": [
                {
                    "month": month,
                    "totalIncome": _totals(5000.0, 5200.0),
                    "totalExpenses": _totals(3100.0, 2400.75),
                    "totalFixedExpenses": _totals(2000.0, 2000.0),
                    "totalFlexibleExpenses": _totals(1100.0, 400.75),
                    "totalNonMonthlyExpenses": _totals(0.0, 0.0),
                }
            ],
        },
        "categoryGroups": [
            {
                "id": "1",
                "name": "Food",
                "type": "expense",
                "groupLevelBudgetingEnabled": False,
                "categories": [
                    {"id": "10", "name": "Groceries"},
                    {"id": "11", "name": "Restaurants"},
                    {"id": "12", "name": "Coffee"},
                ],
            },
            {
                "id": "2",
                "name": "Travel",
                "type": "expense",
                "groupLevelBudgetingEnabled": True,
                "categories": [{"id": "20", "name": "Flights"}],
            },
        ],
    }


def test_budget_model_picks_the_month_and_budgeted_lines() -> None:
    """Only the requested month and only lines with a planned amount are kept."""
    budgets = BudgetData.from_api(budgets_response(), MONTH)

    assert budgets.expenses.planned == 3100.0
    assert budgets.expenses.actual == 2400.75
    assert budgets.expenses.remaining == 699.25
    assert budgets.income.actual == 5200.0
    by_name = {line.name: line for line in budgets.lines}
    assert set(by_name) == {"Groceries", "Restaurants", "Travel"}
    assert by_name["Groceries"].amounts.planned == 600.0
    assert by_name["Groceries"].amounts.remaining == 149.5
    assert by_name["Restaurants"].amounts.remaining == -60.0
    assert by_name["Groceries"].group_name == "Food"
    assert by_name["Travel"].is_group is True


def test_budget_model_tolerates_missing_sections() -> None:
    """An empty or partial response parses to empty totals and no lines."""
    for payload in ({}, {"budgetData": None}, {"budgetData": {"totalsByMonth": []}}):
        budgets = BudgetData.from_api(payload, MONTH)
        assert budgets.expenses is None
        assert budgets.income is None
        assert budgets.lines == []
    # Totals for a different month are not this month's totals.
    assert BudgetData.from_api(budgets_response(OTHER_MONTH), MONTH).expenses is None


def _current_month() -> str:
    return dt_util.now().date().replace(day=1).isoformat()


async def _setup(
    hass: HomeAssistant, api: AsyncMock, *, enabled: bool = True
) -> MockConfigEntry:
    api.get_budgets = AsyncMock(return_value=budgets_response(_current_month()))
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        unique_id=MOCK_ACCOUNT_ID,
        data={CONF_TOKEN: MOCK_TOKEN},
        options={CONF_ENABLE_BUDGETS: enabled},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_budget_sensors(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """Totals and one sensor per budgeted line, for the current month only."""
    await _setup(hass, mock_monarch_api)

    today = dt_util.now().date()
    last_day = calendar.monthrange(today.year, today.month)[1]
    mock_monarch_api.get_budgets.assert_awaited_with(
        start_date=today.replace(day=1).isoformat(),
        end_date=today.replace(day=last_day).isoformat(),
        use_v2_goals=False,
    )

    remaining = hass.states.get("sensor.monarch_budget_expenses_remaining")
    assert remaining.state == "699.25"
    assert remaining.attributes["month"] == _current_month()
    assert remaining.attributes["planned"] == 3100.0
    assert remaining.attributes["actual"] == 2400.75
    assert remaining.attributes["flexible"]["remaining"] == 699.25
    assert hass.states.get("sensor.monarch_budget_expenses_actual").state == "2400.75"
    assert hass.states.get("sensor.monarch_budget_expenses_planned").state == "3100.0"
    assert hass.states.get("sensor.monarch_budget_income_actual").state == "5200.0"

    groceries = hass.states.get("sensor.monarch_budget_groceries")
    assert groceries.state == "149.5"
    assert groceries.attributes["planned"] == 600.0
    assert groceries.attributes["group"] == "Food"
    assert hass.states.get("sensor.monarch_budget_restaurants").state == "-60.0"
    assert hass.states.get("sensor.monarch_budget_travel").state == "180.0"
    assert hass.states.get("sensor.monarch_budget_coffee") is None
    assert hass.states.get("sensor.monarch_budget_food") is None


async def test_budget_lines_follow_changes_in_monarch(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """A newly budgeted category appears; an unbudgeted one goes unavailable."""
    entry = await _setup(hass, mock_monarch_api)
    assert hass.states.get("sensor.monarch_budget_coffee") is None

    changed = budgets_response(_current_month())
    rows = changed["budgetData"]["monthlyAmountsByCategory"]
    rows[2]["monthlyAmounts"] = [_monthly(_current_month(), 40.0, 75.0)]
    rows[1]["monthlyAmounts"] = [_monthly(_current_month(), 0.0, 260.0)]
    mock_monarch_api.get_budgets.return_value = changed
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert hass.states.get("sensor.monarch_budget_coffee").state == "-35.0"
    assert hass.states.get("sensor.monarch_budget_restaurants").state == (
        STATE_UNAVAILABLE
    )


async def test_budget_fetch_failure_leaves_the_rest_working(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """A failing budgets call does not take down the other sensors."""
    entry = await _setup(hass, mock_monarch_api)
    mock_monarch_api.get_budgets.side_effect = RuntimeError("boom")

    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert entry.runtime_data.last_update_success is True
    assert hass.states.get("sensor.monarch_budget_expenses_remaining").state == (
        STATE_UNAVAILABLE
    )
    assert hass.states.get("sensor.monarch_summary_net_worth").state != (
        STATE_UNAVAILABLE
    )


async def test_budgets_are_off_by_default_and_removable(
    hass: HomeAssistant,
    mock_monarch_api: AsyncMock,
    entity_registry: er.EntityRegistry,
) -> None:
    """No call and no entities unless enabled; disabling removes the entities."""
    entry = await _setup(hass, mock_monarch_api, enabled=False)
    mock_monarch_api.get_budgets.assert_not_called()
    assert hass.states.get("sensor.monarch_budget_expenses_remaining") is None

    hass.config_entries.async_update_entry(entry, options={CONF_ENABLE_BUDGETS: True})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entity_registry.async_get("sensor.monarch_budget_groceries") is not None

    hass.config_entries.async_update_entry(entry, options={CONF_ENABLE_BUDGETS: False})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entity_registry.async_get("sensor.monarch_budget_groceries") is None
    assert (
        entity_registry.async_get("sensor.monarch_budget_expenses_remaining") is None
    )
    assert entity_registry.async_get("sensor.monarch_summary_net_worth") is not None


async def test_budget_diagnostics_carry_counts_only(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """The diagnostics dump has budget counts and no names or amounts."""
    entry = await _setup(hass, mock_monarch_api)

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["data"]["budgets"] == {
        "month": _current_month(),
        "has_expense_totals": True,
        "has_income_totals": True,
        "category_line_count": 2,
        "group_line_count": 1,
    }
    dump = str(copy.deepcopy(result))
    for private in ("Groceries", "Restaurants", "Travel", "699.25", "2400.75"):
        assert private not in dump
