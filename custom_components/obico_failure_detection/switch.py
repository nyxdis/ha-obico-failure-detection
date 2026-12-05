"""Switch: turn scheduled checks on or off."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ObicoConfigEntry, ObicoCoordinator
from .entity import ObicoStateEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ObicoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the switch of one printer."""
    async_add_entities([ObicoDetectionSwitch(entry.runtime_data)])


class ObicoDetectionSwitch(ObicoStateEntity, SwitchEntity):
    """Scheduled checks while printing."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: ObicoCoordinator) -> None:
        """Set up the switch."""
        super().__init__(coordinator, "detection")

    @property
    def is_on(self) -> bool:
        """Return whether scheduled checks run."""
        return self.coordinator.enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Run scheduled checks."""
        self.coordinator.async_set_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop scheduled checks."""
        self.coordinator.async_set_enabled(False)
