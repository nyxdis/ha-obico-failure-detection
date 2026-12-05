"""Binary sensor: on while a detected failure stands."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.components.binary_sensor.const import BinarySensorDeviceClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ObicoConfigEntry, ObicoCoordinator
from .entity import ObicoStateEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ObicoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the binary sensor of one printer."""
    async_add_entities([ObicoFailureSensor(entry.runtime_data)])


class ObicoFailureSensor(ObicoStateEntity, BinarySensorEntity):
    """On from a detected failure until printing resumes or a new print starts."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator: ObicoCoordinator) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, "failure_detected")

    @property
    def is_on(self) -> bool:
        """Return whether a detected failure stands."""
        return self.coordinator.data.failure_detected
