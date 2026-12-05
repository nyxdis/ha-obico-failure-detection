"""Base entity."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import ObicoCoordinator


class ObicoEntity(CoordinatorEntity[ObicoCoordinator]):
    """An entity of one watched printer."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: ObicoCoordinator, key: str) -> None:
        """Set the identity shared by all entities."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Obico",
            model="ML API",
            entry_type=DeviceEntryType.SERVICE,
        )


class ObicoStateEntity(ObicoEntity):
    """An entity that keeps its value when a check fails."""

    @property
    def available(self) -> bool:
        """Stay available: the detector state is still valid."""
        return True
