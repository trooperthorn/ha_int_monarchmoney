"""Diagnostics for the Monarch Money integration.

The dump is built from an allow-list. It reports the shape of the data
(counts, account types, flags, timestamps) and never a name, balance,
identifier, or the session token, so it is safe to attach to an issue.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import CONF_TOKEN
from .models import MonarchData
from .update_coordinator import MonarchConfigEntry

# The title is the account email; the unique ID identifies the account.
TO_REDACT = {CONF_TOKEN, "title", "unique_id"}


def _data_shape(data: MonarchData) -> dict[str, Any]:
    """Describe the fetched data without any of its values."""
    return {
        "accounts": [
            {
                "type": account.account_type.name,
                "is_asset": account.is_asset,
                "is_hidden": account.is_hidden,
                "include_in_net_worth": account.include_in_net_worth,
                "has_institution": bool(account.institution.name),
                "is_manual": account.is_manual,
                "has_credential": bool(account.credential_id),
                "update_required": account.update_required,
                "is_disconnected": bool(account.disconnected_at),
                "is_deactivated": bool(account.deactivated_at),
                "has_balance": account.display_balance is not None,
                "updated_at": account.updated_at,
            }
            for account in data.accounts
        ],
        "category_count": len(data.categories),
        "cashflow": {
            "has_summary": bool(data.cashflow and data.cashflow.summary),
            "category_group_types": dict(
                Counter(
                    item.category_group_type
                    for item in (data.cashflow.by_category if data.cashflow else [])
                )
            ),
        },
        "credit_history": {
            "snapshot_count": len(data.credit_history.snapshots),
            "household_user_count": len(data.credit_history.household_users),
        }
        if data.credit_history
        else None,
        "holdings_per_account": [len(group.holdings) for group in data.holdings],
        "recurring_count": len(data.recurring),
        "budgets": {
            "month": data.budgets.month,
            "has_expense_totals": data.budgets.expenses is not None,
            "has_income_totals": data.budgets.income is not None,
            "category_line_count": sum(1 for x in data.budgets.lines if not x.is_group),
            "group_line_count": sum(1 for x in data.budgets.lines if x.is_group),
        }
        if data.budgets
        else None,
        "goal_count": len(data.goals) if data.goals is not None else None,
        "transaction_count": len(data.transactions)
        if data.transactions is not None
        else None,
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: MonarchConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    last_exception = coordinator.last_exception
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "coordinator": {
            "last_update_success": coordinator.last_update_success,
            "update_interval": str(coordinator.update_interval),
            "last_exception": type(last_exception).__name__
            if last_exception
            else None,
        },
        "data": _data_shape(coordinator.data) if coordinator.data else None,
    }
