"""Tests for the savings goal model and sensors."""

from __future__ import annotations

from unittest.mock import AsyncMock

from graphql import print_ast
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.monarchmoney.const import (
    CONF_ENABLE_GOALS,
    CONF_TOKEN,
    DOMAIN,
)
from custom_components.monarchmoney.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.monarchmoney.models import SavingsGoal
from custom_components.monarchmoney.update_coordinator import (
    SAVINGS_GOALS_OPERATION,
    SAVINGS_GOALS_QUERY,
)

from .const import MOCK_ACCOUNT_ID, MOCK_TOKEN


def _goal(goal_id: str, name: str, **extra: object) -> dict:
    return {
        "id": goal_id,
        "name": name,
        "status": "in_progress",
        "archivedAt": None,
        "currentBalance": 2500.0,
        "targetAmount": 10000.0,
        "targetDate": "2027-06-01",
        "plannedMonthlyContribution": 400.0,
        "forecastedCompletionDate": "2028-07-01",
        "estimatedMonthsUntilCompletion": 19,
        **extra,
    }


def goals_response() -> dict:
    """Build a response with the fields the integration's query asks for."""
    return {
        "savingsGoals": [
            _goal("501", "Emergency Fund"),
            _goal("502", "Vacation", currentBalance=300.0, targetAmount=None),
            _goal("503", "Old Car", archivedAt="2026-01-05T00:00:00+00:00"),
        ]
    }


def test_goal_model() -> None:
    """Progress comes from balance and target; archived goals are dropped."""
    goal = SavingsGoal.from_api(_goal("501", "Emergency Fund"))
    assert goal.balance == 2500.0
    assert goal.progress_percent == 25.0
    assert SavingsGoal.from_api(_goal("1", "x", targetAmount=None)).progress_percent is None
    assert SavingsGoal.from_api(_goal("1", "x", targetAmount=0)).progress_percent is None
    assert SavingsGoal.from_api(_goal("1", "x", archivedAt="2026-01-05")) is None
    assert SavingsGoal.from_api(_goal("1", "x", status="archived")) is None
    assert SavingsGoal.from_api({"name": "no id"}) is None
    sparse = SavingsGoal.from_api({"id": 7})
    assert sparse.id == "7"
    assert sparse.balance is None


def test_query_requests_only_read_fields() -> None:
    """The document is a single query, with no mutation in it."""
    document = getattr(SAVINGS_GOALS_QUERY, "document", SAVINGS_GOALS_QUERY)
    text = print_ast(document)
    assert text.startswith(f"query {SAVINGS_GOALS_OPERATION}")
    assert "mutation" not in text


async def _setup(
    hass: HomeAssistant, api: AsyncMock, *, enabled: bool = True
) -> MockConfigEntry:
    api.gql_call = AsyncMock(return_value=goals_response())
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        unique_id=MOCK_ACCOUNT_ID,
        data={CONF_TOKEN: MOCK_TOKEN},
        options={CONF_ENABLE_GOALS: enabled},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_goal_sensors(
    hass: HomeAssistant,
    mock_monarch_api: AsyncMock,
    entity_registry: er.EntityRegistry,
) -> None:
    """One sensor per goal that is not archived."""
    await _setup(hass, mock_monarch_api)

    mock_monarch_api.gql_call.assert_awaited_with(
        operation=SAVINGS_GOALS_OPERATION, graphql_query=SAVINGS_GOALS_QUERY
    )
    fund = hass.states.get("sensor.monarch_goal_emergency_fund")
    assert fund.state == "2500.0"
    assert fund.attributes["target_amount"] == 10000.0
    assert fund.attributes["target_date"] == "2027-06-01"
    assert fund.attributes["progress_percent"] == 25.0
    assert fund.attributes["planned_monthly_contribution"] == 400.0
    assert fund.attributes["months_until_completion"] == 19
    vacation = hass.states.get("sensor.monarch_goal_vacation")
    assert vacation.state == "300.0"
    assert vacation.attributes["progress_percent"] is None
    assert hass.states.get("sensor.monarch_goal_old_car") is None
    assert (
        entity_registry.async_get("sensor.monarch_goal_emergency_fund").unique_id
        == f"{DOMAIN}_{MOCK_ACCOUNT_ID}_goal_501"
    )


async def test_goals_follow_changes_in_monarch(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """A new goal appears; an archived one goes unavailable."""
    entry = await _setup(hass, mock_monarch_api)

    mock_monarch_api.gql_call.return_value = {
        "savingsGoals": [
            _goal("501", "Emergency Fund", status="archived"),
            _goal("504", "New Roof", currentBalance=50.0),
        ]
    }
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert hass.states.get("sensor.monarch_goal_new_roof").state == "50.0"
    assert hass.states.get("sensor.monarch_goal_emergency_fund").state == (
        STATE_UNAVAILABLE
    )


async def test_goal_fetch_failure_leaves_the_rest_working(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """A failing goals call does not take down the other sensors."""
    entry = await _setup(hass, mock_monarch_api)
    mock_monarch_api.gql_call.side_effect = RuntimeError("boom")

    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert entry.runtime_data.last_update_success is True
    assert hass.states.get("sensor.monarch_goal_emergency_fund").state == (
        STATE_UNAVAILABLE
    )
    assert hass.states.get("sensor.monarch_summary_net_worth").state != (
        STATE_UNAVAILABLE
    )


async def test_goals_are_off_by_default_and_removable(
    hass: HomeAssistant,
    mock_monarch_api: AsyncMock,
    entity_registry: er.EntityRegistry,
) -> None:
    """No call and no entities unless enabled; disabling removes the entities."""
    entry = await _setup(hass, mock_monarch_api, enabled=False)
    mock_monarch_api.gql_call.assert_not_called()
    assert hass.states.get("sensor.monarch_goal_emergency_fund") is None

    hass.config_entries.async_update_entry(entry, options={CONF_ENABLE_GOALS: True})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entity_registry.async_get("sensor.monarch_goal_emergency_fund") is not None

    hass.config_entries.async_update_entry(entry, options={CONF_ENABLE_GOALS: False})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entity_registry.async_get("sensor.monarch_goal_emergency_fund") is None
    assert entity_registry.async_get("sensor.monarch_summary_net_worth") is not None


async def test_goal_diagnostics_carry_a_count_only(
    hass: HomeAssistant, mock_monarch_api: AsyncMock
) -> None:
    """The diagnostics dump has the goal count and no names or amounts."""
    entry = await _setup(hass, mock_monarch_api)

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["data"]["goal_count"] == 2
    dump = str(result)
    for private in ("Emergency Fund", "Vacation", "2500.0", "10000.0"):
        assert private not in dump
