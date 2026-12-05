"""Runs the checks for one printer and keeps the result for the entities."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
import math
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    CONF_ACTIVE_STATES,
    CONF_CAMERA,
    CONF_HA_URL,
    CONF_HOST,
    CONF_INTERVAL,
    CONF_LIGHT,
    CONF_SENSITIVITY,
    CONF_STATUS,
    CONF_TOKEN,
    DEFAULT_INTERVAL,
    DEFAULT_SENSITIVITY,
    DOMAIN,
    REQUEST_TIMEOUT_SECONDS,
)
from .detection import DetectorState, Verdict, update

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
SAVE_DELAY_SECONDS = 30

type ObicoConfigEntry = ConfigEntry[ObicoCoordinator]


class ObicoError(Exception):
    """A check could not be completed."""


@dataclass(frozen=True)
class DetectionData:
    """What the entities show."""

    state: DetectorState
    verdict: Verdict | None = None
    failure_detected: bool = False
    last_check: datetime | None = None
    last_failure: datetime | None = None


class ObicoCoordinator(DataUpdateCoordinator[DetectionData]):
    """Checks the camera while a print runs and scores the results."""

    config_entry: ObicoConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ObicoConfigEntry) -> None:
        """Set up the coordinator; nothing runs before ``async_start``."""
        super().__init__(hass, _LOGGER, config_entry=entry, name=entry.title)
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self._state = DetectorState()
        self._lock = asyncio.Lock()
        self._unsubscribe: list[CALLBACK_TYPE] = []
        self._failure_listeners: list[CALLBACK_TYPE] = []
        self.enabled = True
        self.data = DetectionData(state=self._state)

    @property
    def _status_entity(self) -> str:
        return str(self.config_entry.data[CONF_STATUS])

    @property
    def _active_states(self) -> set[str]:
        return {str(state) for state in self.config_entry.data[CONF_ACTIVE_STATES]}

    @property
    def printing(self) -> bool:
        """Return whether the printer reports a running print."""
        state = self.hass.states.get(self._status_entity)
        return state is not None and state.state in self._active_states

    async def async_start(self) -> None:
        """Load the saved state and start watching the printer."""
        if (stored := await self._store.async_load()) is not None:
            self._state = DetectorState.from_dict(stored.get("state", {}))
            self.enabled = bool(stored.get("enabled", True))
            last_failure = stored.get("last_failure")
            self.data = DetectionData(
                state=self._state,
                failure_detected=bool(stored.get("failure_detected", False)),
                last_failure=(
                    dt_util.parse_datetime(last_failure) if last_failure else None
                ),
            )
        interval = self.config_entry.options.get(CONF_INTERVAL, DEFAULT_INTERVAL)
        self._unsubscribe = [
            async_track_state_change_event(
                self.hass, [self._status_entity], self._async_status_changed
            ),
            async_track_time_interval(
                self.hass, self._async_tick, timedelta(seconds=interval)
            ),
        ]

    async def async_stop(self) -> None:
        """Stop watching and write the state to disk."""
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe = []
        await self._store.async_save(self._storage_data())

    def async_add_failure_listener(self, listener: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """Call ``listener`` each time a failure is detected."""
        self._failure_listeners.append(listener)
        return lambda: self._failure_listeners.remove(listener)

    def async_set_enabled(self, enabled: bool) -> None:
        """Turn scheduled checks on or off."""
        self.enabled = enabled
        self._schedule_save()
        self.async_update_listeners()

    def _storage_data(self) -> dict[str, Any]:
        last_failure = self.data.last_failure
        return {
            "state": self._state.as_dict(),
            "enabled": self.enabled,
            "failure_detected": self.data.failure_detected,
            "last_failure": last_failure.isoformat() if last_failure else None,
        }

    def _schedule_save(self) -> None:
        self._store.async_delay_save(self._storage_data, SAVE_DELAY_SECONDS)

    @callback
    def _async_status_changed(self, event: Event[EventStateChangedData]) -> None:
        """Start afresh when the printer begins or resumes printing."""
        old, new = event.data["old_state"], event.data["new_state"]
        if new is None or new.state not in self._active_states:
            return
        # A dropout or restart of the status entity is not a new print.
        if old is None or old.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return
        if old.state in self._active_states:
            return
        self._state.reset_for_print()
        self._schedule_save()
        if self.enabled:
            self.config_entry.async_create_task(
                self.hass, self._async_light_on(), "light on at print start"
            )
        self.async_set_updated_data(
            DetectionData(
                state=self._state,
                last_check=self.data.last_check,
                last_failure=self.data.last_failure,
            )
        )

    async def _async_tick(self, now: datetime) -> None:
        """Run a scheduled check if a print is running."""
        if not self.enabled or not self.printing or self._lock.locked():
            return
        await self.async_check()

    async def async_check(self) -> None:
        """Check the camera once and publish the result."""
        async with self._lock:
            try:
                detections = await self._async_fetch_detections()
            except ObicoError as err:
                # Logged once by the coordinator until a check works again.
                self.async_set_update_error(err)
                return
            self._async_process(detections)

    @callback
    def _async_process(self, detections: list[Any]) -> None:
        """Score one frame's detections and publish the result."""
        now = dt_util.utcnow()
        sensitivity = self.config_entry.options.get(
            CONF_SENSITIVITY, DEFAULT_SENSITIVITY
        )
        verdict = update(self._state, detections, sensitivity)
        last_failure = self.data.last_failure
        failure_detected = self.data.failure_detected
        fire = verdict.failing
        if fire:
            failure_detected = True
            last_failure = now
        self.async_set_updated_data(
            DetectionData(
                state=self._state,
                verdict=verdict,
                failure_detected=failure_detected,
                last_check=now,
                last_failure=last_failure,
            )
        )
        if fire:
            for listener in list(self._failure_listeners):
                listener()
            # Start counting again, so the same failure is not reported on
            # every following frame.
            self._state.reset_for_print()
        if self._state.lifetime_frame % 30 == 0:
            # async_delay_save moves the write back on every call, so during a
            # print it would never happen.
            self.config_entry.async_create_task(
                self.hass, self._store.async_save(self._storage_data()), "save state"
            )
        else:
            self._schedule_save()

    async def _async_fetch_detections(self) -> list[Any]:
        """Ask the ML server about the camera's current image."""
        data = self.config_entry.data
        camera = self.hass.states.get(data[CONF_CAMERA])
        if camera is None or camera.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            raise ObicoError(f"camera {data[CONF_CAMERA]} is not available")
        picture = camera.attributes.get("entity_picture")
        if not picture:
            raise ObicoError(f"camera {data[CONF_CAMERA]} has no image")
        await self._async_light_on()
        image_url = f"{str(data[CONF_HA_URL]).rstrip('/')}{picture}"
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(
                f"{str(data[CONF_HOST]).rstrip('/')}/p/",
                params={"img": image_url},
                headers={"Authorization": f"Bearer {data[CONF_TOKEN]}"},
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS),
            ) as response:
                result = await response.json(content_type=None)
                if response.status != 200:
                    message = (
                        result.get("message") if isinstance(result, dict) else None
                    )
                    raise ObicoError(
                        f"ML server answered {response.status}"
                        + (f": {message}" if message else "")
                    )
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise ObicoError(f"ML server request failed: {err!r}") from err
        detections = result.get("detections") if isinstance(result, dict) else None
        if not isinstance(detections, list):
            raise ObicoError("ML server answer has no detections list")
        if not all(
            isinstance(item, list | tuple)
            and len(item) >= 2
            and isinstance(item[1], int | float)
            and not isinstance(item[1], bool)
            and math.isfinite(item[1])
            for item in detections
        ):
            raise ObicoError("ML server answer has malformed detections")
        return detections

    async def _async_light_on(self) -> None:
        """Turn the configured light on if it is off, so the camera sees the print."""
        light = self.config_entry.options.get(CONF_LIGHT)
        if not light:
            return
        state = self.hass.states.get(light)
        if state is None or state.state != STATE_OFF:
            return
        try:
            await self.hass.services.async_call(
                "light", SERVICE_TURN_ON, {ATTR_ENTITY_ID: light}, blocking=True
            )
        except HomeAssistantError as err:
            _LOGGER.warning("Could not turn on %s: %s", light, err)
