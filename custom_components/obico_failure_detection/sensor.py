"""Sensors: the failure confidence and the values behind it."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import DetectionData, ObicoConfigEntry, ObicoCoordinator
from .entity import ObicoEntity


@dataclass(frozen=True, kw_only=True)
class ObicoSensorDescription(SensorEntityDescription):
    """A sensor and where its value comes from."""

    value_fn: Callable[[DetectionData], float | int | datetime | None]
    # Values of the last check go unavailable when the check fails.
    from_check: bool = True


def _verdict(field: str) -> Callable[[DetectionData], float | None]:
    def value(data: DetectionData) -> float | None:
        if data.verdict is None:
            return None
        result = getattr(data.verdict, field)
        return None if result is None else float(result)

    return value


def _diagnostic(
    key: str,
    value_fn: Callable[[DetectionData], float | int | None],
    from_check: bool = True,
) -> ObicoSensorDescription:
    return ObicoSensorDescription(
        key=key,
        value_fn=value_fn,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        suggested_display_precision=3,
        from_check=from_check,
    )


SENSORS: tuple[ObicoSensorDescription, ...] = (
    ObicoSensorDescription(
        key="confidence",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=lambda data: (
            None if data.verdict is None else round(data.verdict.confidence * 100, 1)
        ),
    ),
    ObicoSensorDescription(
        key="raw_score",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=_verdict("p_sum"),
    ),
    ObicoSensorDescription(
        key="last_check",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.last_check,
        from_check=False,
    ),
    ObicoSensorDescription(
        key="last_failure",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: data.last_failure,
        from_check=False,
    ),
    _diagnostic(
        "detections",
        lambda data: None if data.verdict is None else data.verdict.detections,
    ),
    _diagnostic("adjusted_ewm_mean", _verdict("adjusted_ewm_mean")),
    _diagnostic("rolling_mean_diff", _verdict("rolling_mean_diff")),
    _diagnostic("warning_threshold", _verdict("warning_threshold")),
    _diagnostic("failure_threshold", _verdict("failure_threshold")),
    _diagnostic("ewm_mean", lambda data: data.state.ewm_mean, from_check=False),
    _diagnostic(
        "rolling_mean_short",
        lambda data: data.state.rolling_mean_short,
        from_check=False,
    ),
    _diagnostic(
        "rolling_mean_long", lambda data: data.state.rolling_mean_long, from_check=False
    ),
    _diagnostic(
        "current_frame", lambda data: data.state.current_frame, from_check=False
    ),
    _diagnostic(
        "lifetime_frame", lambda data: data.state.lifetime_frame, from_check=False
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ObicoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors of one printer."""
    coordinator = entry.runtime_data
    async_add_entities(ObicoSensor(coordinator, description) for description in SENSORS)


class ObicoSensor(ObicoEntity, SensorEntity):
    """A value of the last check, or one that outlives a failed check."""

    entity_description: ObicoSensorDescription

    def __init__(
        self, coordinator: ObicoCoordinator, description: ObicoSensorDescription
    ) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        """Return whether the value is valid; check values need a working check."""
        return not self.entity_description.from_check or super().available

    @property
    def native_value(self) -> float | int | datetime | None:
        """Return the value from the coordinator's data."""
        return self.entity_description.value_fn(self.coordinator.data)
