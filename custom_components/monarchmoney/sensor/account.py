"""Per-account balance sensor for Monarch Money."""

from __future__ import annotations

from typing import Any

from ..const import DOMAIN
from ..models import Account
from ..update_coordinator import MonarchCoordinator
from .base import MonarchSensorEntity
from .constants import SENSOR_TYPES_GROUP

ACCOUNT_UNIQUE_ID_PART = "account_"

_ICON_BY_TYPE = {spec["type"]: spec["icon"] for spec in SENSOR_TYPES_GROUP.values()}


def account_is_listed(account: Account) -> bool:
    """Return True for an account that gets its own sensor.

    Hidden and deactivated accounts are left out, matching what the Monarch
    account list shows.
    """
    return bool(account.id) and not account.is_hidden and not account.deactivated_at


class MonarchAccountSensor(MonarchSensorEntity):
    """Balance of one Monarch account, as Monarch displays it.

    Liabilities report the amount owed as a positive number, the same way
    the per-type sensors do.
    """

    def __init__(
        self, coordinator: MonarchCoordinator, account: Account, unique_id: str
    ) -> None:
        """Initialize the account sensor."""
        super().__init__(coordinator, unique_id)
        self._account_id = account.id
        self._attr_name = f"Account {account.display_name}"
        self._attr_unique_id = (
            f"{DOMAIN}_{unique_id}_{ACCOUNT_UNIQUE_ID_PART}{account.id}"
        )
        self._attr_icon = _ICON_BY_TYPE.get(account.account_type.name, "mdi:bank")

    @property
    def _account(self) -> Account | None:
        data = self.coordinator.data
        if not data:
            return None
        for account in data.accounts:
            if account.id == self._account_id:
                return account if account_is_listed(account) else None
        return None

    @property
    def available(self) -> bool:
        """Unavailable once Monarch stops listing the account."""
        return super().available and self._account is not None

    @property
    def native_value(self) -> float | None:
        """Return the balance Monarch displays for the account."""
        account = self._account
        return account.display_balance if account else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return account details; liability fields only where Monarch has them."""
        account = self._account
        if account is None:
            return {}
        attrs: dict[str, Any] = {
            "institution": account.institution.name or None,
            "account_type": account.account_type.name,
            "account_subtype": account.subtype or None,
            "is_asset": account.is_asset,
            "include_in_net_worth": account.include_in_net_worth,
            "is_manual": account.is_manual,
            "last_updated": account.updated_at or None,
        }
        for key, value in (
            ("credit_limit", account.credit_limit),
            ("apr", account.apr),
            ("interest_rate", account.interest_rate),
            ("minimum_payment", account.minimum_payment),
        ):
            if value is not None:
                attrs[key] = value
        return attrs
