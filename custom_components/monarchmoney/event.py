"""Event platform for Monarch Money: new large transactions."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CONF_ENABLE_TRANSACTIONS,
    CONF_TRANSACTIONS_MIN_AMOUNT,
    DEFAULT_TRANSACTIONS_MIN_AMOUNT,
    DOMAIN,
)
from .entity import MonarchEntity
from .models import Transaction
from .update_coordinator import MonarchConfigEntry, MonarchCoordinator

TRANSACTION_EVENT_UNIQUE_ID_PART = "transaction_event"
EVENT_TRANSACTION = "transaction"
# Enough to cover every poll window many times over without growing forever.
_MAX_SEEN = 2000


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: MonarchConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the transaction event entity when the option is on."""
    if not config_entry.options.get(CONF_ENABLE_TRANSACTIONS, False):
        return
    async_add_entities(
        [
            MonarchTransactionEvent(
                config_entry.runtime_data,
                config_entry.unique_id,
                float(
                    config_entry.options.get(
                        CONF_TRANSACTIONS_MIN_AMOUNT, DEFAULT_TRANSACTIONS_MIN_AMOUNT
                    )
                ),
            )
        ]
    )


class MonarchTransactionEvent(MonarchEntity, EventEntity):
    """Fires once for each new transaction at or above the minimum amount.

    The transactions present when the entity is created are taken as already
    seen, so a restart or reload does not replay them. A transaction that
    arrives and leaves the fetched window while Home Assistant is down is
    never reported.
    """

    _attr_event_types = [EVENT_TRANSACTION]
    _attr_icon = "mdi:cash-fast"
    _attr_name = "Large Transaction"

    def __init__(
        self, coordinator: MonarchCoordinator, unique_id: str, min_amount: float
    ) -> None:
        """Initialize and mark the current transactions as seen."""
        super().__init__(coordinator, unique_id)
        self._attr_unique_id = (
            f"{DOMAIN}_{unique_id}_{TRANSACTION_EVENT_UNIQUE_ID_PART}"
        )
        self._min_amount = min_amount
        # Insertion ordered, so the oldest IDs can be dropped first.
        self._seen: dict[str, None] = {}
        # False until one successful fetch has been taken as the baseline.
        self._seeded = False
        self._take_new()

    def _take_new(self) -> list[Transaction]:
        """Record the fetched transactions and return the unseen ones."""
        data = self.coordinator.data
        if not data or data.transactions is None:
            return []
        new = [t for t in data.transactions if t.id not in self._seen]
        for transaction in new:
            self._seen[transaction.id] = None
        while len(self._seen) > _MAX_SEEN:
            del self._seen[next(iter(self._seen))]
        if not self._seeded:
            self._seeded = True
            return []
        return new

    @callback
    def _handle_coordinator_update(self) -> None:
        """Fire an event per new large transaction, oldest first."""
        for transaction in reversed(self._take_new()):
            if transaction.amount is None or abs(transaction.amount) < self._min_amount:
                continue
            self._trigger_event(EVENT_TRANSACTION, transaction.as_dict())
            self.async_write_ha_state()
        super()._handle_coordinator_update()
