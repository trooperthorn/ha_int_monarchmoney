"""Savings goal sensors for Monarch Money."""

from __future__ import annotations

from typing import Any

from ..const import DOMAIN
from ..models import SavingsGoal
from ..update_coordinator import MonarchCoordinator
from .base import MonarchSensorEntity

GOAL_UNIQUE_ID_PART = "goal_"


class MonarchGoalSensor(MonarchSensorEntity):
    """Current balance of one savings goal."""

    _attr_icon = "mdi:piggy-bank-outline"

    def __init__(
        self, coordinator: MonarchCoordinator, goal: SavingsGoal, unique_id: str
    ) -> None:
        """Initialize the goal sensor."""
        super().__init__(coordinator, unique_id)
        self._goal_id = goal.id
        self._attr_name = f"Goal {goal.name}"
        self._attr_unique_id = f"{DOMAIN}_{unique_id}_{GOAL_UNIQUE_ID_PART}{goal.id}"

    @property
    def _goal(self) -> SavingsGoal | None:
        data = self.coordinator.data
        if not data or data.goals is None:
            return None
        for goal in data.goals:
            if goal.id == self._goal_id:
                return goal
        return None

    @property
    def available(self) -> bool:
        """Unavailable once the goal is archived, deleted or not fetched."""
        return super().available and self._goal is not None

    @property
    def native_value(self) -> float | None:
        """Return the amount saved toward the goal."""
        goal = self._goal
        return goal.balance if goal else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the target and the progress toward it."""
        goal = self._goal
        if goal is None:
            return {}
        return {
            "target_amount": goal.target_amount,
            "target_date": goal.target_date,
            "progress_percent": goal.progress_percent,
            "planned_monthly_contribution": goal.planned_monthly_contribution,
            "forecasted_completion_date": goal.forecasted_completion_date,
            "months_until_completion": goal.months_until_completion,
            "status": goal.status,
        }
