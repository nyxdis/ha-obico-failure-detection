"""Button: check the camera now, printing or not."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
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
    """Add the button of one printer."""
    async_add_entities([ObicoCheckButton(entry.runtime_data)])


class ObicoCheckButton(ObicoStateEntity, ButtonEntity):
    """Runs one check, which counts like a scheduled one."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: ObicoCoordinator) -> None:
        """Set up the button."""
        super().__init__(coordinator, "check_now")

    async def async_press(self) -> None:
        """Check the camera once."""
        await self.coordinator.async_check()
