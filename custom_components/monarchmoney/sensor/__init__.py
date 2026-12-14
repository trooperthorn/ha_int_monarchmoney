"""Sensor platform for Monarch Money integration."""

from __future__ import annotations

import logging

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from ..const import (
    CONF_ENABLE_ACCOUNTS,
    CONF_ENABLE_AGGREGATED_HOLDINGS,
    CONF_ENABLE_BUDGETS,
    CONF_ENABLE_CREDIT_SCORE,
    CONF_ENABLE_GOALS,
    CONF_ENABLE_HOLDINGS,
    DOMAIN,
)
from ..update_coordinator import MonarchConfigEntry
from .account import MonarchAccountSensor, account_is_listed
from .aggregated_holding import MonarchAggregatedHoldingSensor
from .budget import (
    BUDGET_TOTALS,
    MonarchBudgetLineSensor,
    MonarchBudgetTotalSensor,
    budget_line_key,
)
from .cashflow import MonarchMoneyCashFlowSensor
from .category import MonarchMoneyCategorySensor
from .constants import ATTR_OTHER, SENSOR_TYPES_GROUP
from .credit_score import MonarchCreditScoreSensor
from .expense import MonarchMoneyExpenseSensor
from .goal import MonarchGoalSensor
from .holding import MonarchHoldingSensor
from .income import MonarchMoneyIncomeSensor
from .net_worth import MonarchMoneyNetWorthSensor
from .summary import MonarchMoneyTotalAssetsSensor, MonarchMoneyTotalLiabilitiesSensor

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: MonarchConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Monarch Money sensors from a config entry."""
    coordinator = config_entry.runtime_data
    unique_id = config_entry.unique_id
    options = config_entry.options
    data = coordinator.data

    # Check which account types have data for conditional sensors
    account_types_present: set[str] = set()
    if data:
        account_types_present = {a.account_type.name for a in data.accounts}

    sensors: list[SensorEntity] = []
    for category in SENSOR_TYPES_GROUP:
        if category == ATTR_OTHER and "other" not in account_types_present:
            continue
        sensors.append(MonarchMoneyCategorySensor(coordinator, category, unique_id))

    sensors.append(MonarchMoneyNetWorthSensor(coordinator, unique_id))
    sensors.append(MonarchMoneyTotalAssetsSensor(coordinator, unique_id))
    sensors.append(MonarchMoneyTotalLiabilitiesSensor(coordinator, unique_id))
    sensors.append(MonarchMoneyCashFlowSensor(coordinator, unique_id))
    sensors.append(MonarchMoneyIncomeSensor(coordinator, unique_id))
    sensors.append(MonarchMoneyExpenseSensor(coordinator, unique_id))

    # Migrate: remove legacy cashflow entities renamed to *_this_month
    ent_reg = er.async_get(hass)
    legacy_cashflow_ids = [
        f"{DOMAIN}_{unique_id}_cash_flow",
        f"{DOMAIN}_{unique_id}_income",
        f"{DOMAIN}_{unique_id}_expense",
    ]
    for legacy_uid in legacy_cashflow_ids:
        old_eid = ent_reg.async_get_entity_id("sensor", DOMAIN, legacy_uid)
        if old_eid:
            _LOGGER.debug("Removing legacy cashflow entity %s", old_eid)
            ent_reg.async_remove(old_eid)

    # Optional: Credit score sensors (per household user)
    if options.get(CONF_ENABLE_CREDIT_SCORE, False) and data and data.credit_history:
        credit = data.credit_history
        user_names = {u.id: u.display_name for u in credit.household_users}
        user_ids_with_scores = {s.user_id for s in credit.snapshots if s.user_id}

        for user_id in user_ids_with_scores:
            display_name = user_names.get(user_id, "Unknown")
            sensors.append(
                MonarchCreditScoreSensor(coordinator, unique_id, user_id, display_name)
            )

        # Remove legacy single credit score entity
        old_entity_id = ent_reg.async_get_entity_id(
            "sensor", DOMAIN, f"{DOMAIN}_{unique_id}_credit_score"
        )
        if old_entity_id:
            _LOGGER.debug("Removing legacy credit score entity %s", old_entity_id)
            ent_reg.async_remove(old_entity_id)

    # Optional: Per-account holding sensors
    if options.get(CONF_ENABLE_HOLDINGS, False) and data:
        for acct_holdings in data.holdings:
            for holding in acct_holdings.holdings:
                sensors.append(
                    MonarchHoldingSensor(
                        coordinator, holding, acct_holdings.account, unique_id
                    )
                )

    # Optional: Aggregated holding sensors (grouped by ticker)
    if options.get(CONF_ENABLE_AGGREGATED_HOLDINGS, False) and data:
        aggregated: dict[str, dict] = {}
        for acct_holdings in data.holdings:
            for holding in acct_holdings.holdings:
                ticker = holding.security.ticker
                if not ticker:
                    continue
                if ticker not in aggregated:
                    aggregated[ticker] = {
                        "ticker": ticker,
                        "security_name": holding.security.name,
                        "security_type": holding.security.type_display,
                        "current_price": holding.security.current_price,
                        "one_day_change_percent": holding.security.one_day_change_percent,
                        "one_day_change_dollars": holding.security.one_day_change_dollars,
                        "total_value": 0.0,
                        "quantity": 0.0,
                        "basis": 0.0,
                        "accounts": [],
                    }
                agg = aggregated[ticker]
                agg["total_value"] += holding.total_value or 0.0
                agg["quantity"] += holding.quantity or 0.0
                agg["basis"] += holding.basis or 0.0
                agg["accounts"].append(acct_holdings.account.display_name)

        for agg_data in aggregated.values():
            sensors.append(
                MonarchAggregatedHoldingSensor(coordinator, agg_data, unique_id)
            )

    async_add_entities(sensors, True)

    # Per-account sensors. Accounts linked in Monarch after setup get their
    # sensor on the next refresh, without a reload.
    if options.get(CONF_ENABLE_ACCOUNTS, True):
        known_account_ids: set[str] = set()

        @callback
        def _add_new_accounts() -> None:
            if not coordinator.data:
                return
            new = [
                account
                for account in coordinator.data.accounts
                if account_is_listed(account) and account.id not in known_account_ids
            ]
            if new:
                known_account_ids.update(account.id for account in new)
                async_add_entities(
                    MonarchAccountSensor(coordinator, account, unique_id)
                    for account in new
                )

        _add_new_accounts()
        config_entry.async_on_unload(coordinator.async_add_listener(_add_new_accounts))

    # Budget sensors. A category that gets a budget later in Monarch gets its
    # sensor on the next refresh.
    if options.get(CONF_ENABLE_BUDGETS, False):
        async_add_entities(
            MonarchBudgetTotalSensor(coordinator, description, unique_id)
            for description in BUDGET_TOTALS
        )
        known_budget_lines: set[str] = set()

        @callback
        def _add_new_budget_lines() -> None:
            if not coordinator.data or not coordinator.data.budgets:
                return
            new = [
                line
                for line in coordinator.data.budgets.lines
                if budget_line_key(line) not in known_budget_lines
            ]
            if new:
                known_budget_lines.update(budget_line_key(line) for line in new)
                async_add_entities(
                    MonarchBudgetLineSensor(coordinator, line, unique_id)
                    for line in new
                )

        _add_new_budget_lines()
        config_entry.async_on_unload(
            coordinator.async_add_listener(_add_new_budget_lines)
        )

    # Savings goal sensors. A goal created later in Monarch gets its sensor
    # on the next refresh.
    if options.get(CONF_ENABLE_GOALS, False):
        known_goals: set[str] = set()

        @callback
        def _add_new_goals() -> None:
            if not coordinator.data or not coordinator.data.goals:
                return
            new = [g for g in coordinator.data.goals if g.id not in known_goals]
            if new:
                known_goals.update(g.id for g in new)
                async_add_entities(
                    MonarchGoalSensor(coordinator, goal, unique_id) for goal in new
                )

        _add_new_goals()
        config_entry.async_on_unload(coordinator.async_add_listener(_add_new_goals))
