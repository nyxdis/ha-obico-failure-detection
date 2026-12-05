"""Event entity: fires once per detected failure, for automations."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import EVENT_FAILURE_DETECTED
from .coordinator import ObicoConfigEntry, ObicoCoordinator
from .entity import ObicoStateEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ObicoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the event entity of one printer."""
    async_add_entities([ObicoFailureEvent(entry.runtime_data)])


class ObicoFailureEvent(ObicoStateEntity, EventEntity):
    """Fires when a failure is detected."""

    _attr_event_types = [EVENT_FAILURE_DETECTED]

    def __init__(self, coordinator: ObicoCoordinator) -> None:
        """Set up the event entity."""
        super().__init__(coordinator, "failure")

    async def async_added_to_hass(self) -> None:
        """Listen for failures."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.coordinator.async_add_failure_listener(self._async_failure)
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Ignore ordinary updates: only failures change this entity."""

    @callback
    def _async_failure(self) -> None:
        verdict = self.coordinator.data.verdict
        self._trigger_event(
            EVENT_FAILURE_DETECTED,
            {
                "confidence": None
                if verdict is None
                else round(verdict.confidence * 100, 1),
                "raw_score": None if verdict is None else verdict.p_sum,
            },
        )
        self.async_write_ha_state()
