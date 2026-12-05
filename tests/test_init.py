"""Checks, entities, the failure event and saved state."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.obico_failure_detection.const import (
    CONF_ACTIVE_STATES,
    CONF_INTERVAL,
    CONF_LIGHT,
    DOMAIN,
)

from .conftest import (
    CAMERA,
    ENTRY_DATA,
    HA_URL,
    HOST,
    PICTURE,
    STATUS,
    box,
    mock_detections,
)

CONFIDENCE = "sensor.printer_failure_confidence"
RAW_SCORE = "sensor.printer_raw_score"
FAILURE = "binary_sensor.printer_failure_detected"
LAST_FAILURE = "sensor.printer_last_failure"
EVENT = "event.printer_failure"
SWITCH = "switch.printer_detection"
BUTTON = "button.printer_check_now"


async def _tick(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, count: int = 1
) -> None:
    """Let ``count`` scheduled checks happen."""
    for _ in range(count):
        freezer.tick(timedelta(seconds=10))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()


async def _start_print(hass: HomeAssistant) -> None:
    hass.states.async_set(STATUS, "printing")
    await hass.async_block_till_done()


async def test_entities(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """The main entities exist; the internals are there but disabled."""
    assert hass.states.get(CONFIDENCE).state == STATE_UNKNOWN
    assert hass.states.get(FAILURE).state == STATE_OFF
    assert hass.states.get(EVENT).state == STATE_UNKNOWN
    assert hass.states.get(SWITCH).state == STATE_ON
    assert hass.states.get(BUTTON) is not None
    registry = er.async_get(hass)
    internal = registry.async_get("sensor.printer_long_rolling_mean")
    assert internal is not None
    assert internal.disabled_by is er.RegistryEntryDisabler.INTEGRATION


async def test_checks_only_while_printing(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Idle printers are left alone; a print is checked with the camera image."""
    await _tick(hass, freezer, 3)
    assert aioclient_mock.call_count == 0

    await _start_print(hass)
    await _tick(hass, freezer, 2)
    assert aioclient_mock.call_count == 2
    method, url, _, headers = aioclient_mock.mock_calls[0]
    assert method == "GET"
    assert str(url.with_query(None)) == f"{HOST}/p/"
    assert url.query["img"] == f"{HA_URL}{PICTURE}"
    assert headers["Authorization"] == "Bearer test-token"
    assert hass.states.get(RAW_SCORE).state == "0.0"

    hass.states.async_set(STATUS, "paused")
    await _tick(hass, freezer, 2)
    assert aioclient_mock.call_count == 2


async def test_switch_stops_checks(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """With detection off nothing is checked, and the choice is saved."""
    await _start_print(hass)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": SWITCH}, blocking=True
    )
    await _tick(hass, freezer, 2)
    assert aioclient_mock.call_count == 0
    assert hass.states.get(SWITCH).state == STATE_OFF

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(SWITCH).state == STATE_OFF

    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": SWITCH}, blocking=True
    )
    await _tick(hass, freezer)
    assert aioclient_mock.call_count == 1


async def test_failure_is_reported_once(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A failing print turns the sensor on and fires one event, then clears."""
    await _start_print(hass)
    await _tick(hass, freezer, 40)
    assert hass.states.get(CONFIDENCE).state == "0.0"
    assert hass.states.get(FAILURE).state == STATE_OFF

    mock_detections(aioclient_mock, [box(0.9), box(0.8)])
    await _tick(hass, freezer, 12)
    assert hass.states.get(FAILURE).state == STATE_ON
    event = hass.states.get(EVENT)
    assert event.attributes["event_type"] == "failure_detected"
    # The alert follows the smoothed score, which can still sit in the warning
    # band of the confidence scale (above 33 %).
    assert event.attributes["confidence"] > 33
    fired_at = event.state
    assert fired_at != STATE_UNKNOWN

    # The counters restart, so the next frames are a warm-up and stay quiet.
    await _tick(hass, freezer, 5)
    assert hass.states.get(EVENT).state == fired_at
    assert hass.states.get(FAILURE).state == STATE_ON

    # Pausing keeps the failure; resuming clears it.
    hass.states.async_set(STATUS, "paused")
    await hass.async_block_till_done()
    assert hass.states.get(FAILURE).state == STATE_ON
    await _start_print(hass)
    assert hass.states.get(FAILURE).state == STATE_OFF


async def test_button_checks_when_idle(
    hass: HomeAssistant, entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """The button checks the camera even without a print."""
    mock_detections(aioclient_mock, [box(0.25), box(0.5)])
    await hass.services.async_call(
        "button", "press", {"entity_id": BUTTON}, blocking=True
    )
    assert aioclient_mock.call_count == 1
    assert hass.states.get(RAW_SCORE).state == "0.75"


@pytest.mark.parametrize(
    "broken",
    [
        {"status": 400, "json": {"detections": [], "message": "Failed to get image"}},
        {"status": 200, "json": {"unexpected": True}},
        {"status": 200, "text": "not json"},
        {"exc": TimeoutError()},
        {"status": 200, "json": {"detections": [["failure"]]}},
        {
            "status": 200,
            "text": '{"detections": [["failure", NaN, [0, 0, 1, 1]]]}',
        },
    ],
)
async def test_server_errors(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    broken: dict[str, Any],
) -> None:
    """A failed check is logged once, hides the check values and recovers."""
    await _start_print(hass)
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{HOST}/p/", **broken)
    await _tick(hass, freezer, 3)
    assert hass.states.get(CONFIDENCE).state == STATE_UNAVAILABLE
    assert hass.states.get(FAILURE).state == STATE_OFF
    assert caplog.text.count("Error requesting Printer data") == 1

    mock_detections(aioclient_mock, [])
    await _tick(hass, freezer)
    assert hass.states.get(CONFIDENCE).state == "0.0"


@pytest.mark.parametrize(
    ("state", "attributes"),
    [(STATE_UNAVAILABLE, {}), ("idle", {})],
)
async def test_camera_problems(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
    state: str,
    attributes: dict[str, Any],
) -> None:
    """Without a camera image the ML server is not asked."""
    hass.states.async_set(CAMERA, state, attributes)
    await _start_print(hass)
    await _tick(hass, freezer)
    assert aioclient_mock.call_count == 0
    assert hass.states.get(CONFIDENCE).state == STATE_UNAVAILABLE


async def test_light_is_turned_on(
    hass: HomeAssistant,
    printer: None,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A configured light is turned on at print start and before a check."""
    mock_detections(aioclient_mock, [])
    calls = async_mock_service(hass, "light", "turn_on")
    hass.states.async_set("light.chamber", STATE_OFF)
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        title="Printer",
        data=ENTRY_DATA,
        options={CONF_LIGHT: "light.chamber", CONF_INTERVAL: 10},
    )
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await _start_print(hass)
    assert len(calls) == 1
    assert calls[0].data == {"entity_id": "light.chamber"}

    # Still off (the mocked service changes nothing): the check tries again.
    await _tick(hass, freezer)
    assert len(calls) == 2

    hass.states.async_set("light.chamber", STATE_ON)
    await _tick(hass, freezer)
    assert len(calls) == 2


async def test_state_survives_a_restart(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Frame counts and means are saved on unload and loaded again."""
    mock_detections(aioclient_mock, [box(0.2)])
    await _start_print(hass)
    await _tick(hass, freezer, 7)
    before = entry.runtime_data.data.state.as_dict()
    assert before["lifetime_frame"] == 7

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.data.state.as_dict() == before


async def test_new_print_starts_fresh(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A new print resets the print's counters, not the long-term values."""
    mock_detections(aioclient_mock, [box(0.2)])
    await _start_print(hass)
    await _tick(hass, freezer, 5)
    hass.states.async_set(STATUS, "finished")
    await _start_print(hass)
    state = entry.runtime_data.data.state
    assert state.current_frame == 0
    assert state.ewm_mean == 0.0
    assert state.lifetime_frame == 5
    assert state.rolling_mean_long > 0


async def test_dropout_of_status_is_not_a_new_print(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Unavailable in between keeps the counters and a standing failure."""
    await _start_print(hass)
    await _tick(hass, freezer, 40)
    mock_detections(aioclient_mock, [box(0.9), box(0.8)])
    await _tick(hass, freezer, 12)
    assert hass.states.get(FAILURE).state == STATE_ON
    await _tick(hass, freezer, 5)
    frames = entry.runtime_data.data.state.current_frame
    assert frames > 0

    hass.states.async_set(STATUS, STATE_UNAVAILABLE)
    await _start_print(hass)
    assert hass.states.get(FAILURE).state == STATE_ON
    assert entry.runtime_data.data.state.current_frame == frames


async def test_change_between_active_states_is_not_a_new_print(
    hass: HomeAssistant,
    printer: None,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Going from one printing state to another keeps the counters."""
    mock_detections(aioclient_mock, [box(0.2)])
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        title="Printer",
        data={**ENTRY_DATA, CONF_ACTIVE_STATES: ["printing", "running"]},
    )
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await _start_print(hass)
    await _tick(hass, freezer, 5)

    hass.states.async_set(STATUS, "running")
    await hass.async_block_till_done()
    assert config_entry.runtime_data.data.state.current_frame == 5


async def test_broken_light_does_not_stop_a_check(
    hass: HomeAssistant,
    printer: None,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A light service that fails is logged and the check still runs."""

    async def broken(call: ServiceCall) -> None:
        raise HomeAssistantError("light is broken")

    mock_detections(aioclient_mock, [])
    hass.services.async_register("light", "turn_on", broken)
    hass.states.async_set("light.chamber", STATE_OFF)
    config_entry = MockConfigEntry(
        domain=DOMAIN,
        title="Printer",
        data=ENTRY_DATA,
        options={CONF_LIGHT: "light.chamber"},
    )
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await _start_print(hass)
    await _tick(hass, freezer)
    assert aioclient_mock.call_count == 1


async def test_failure_survives_a_reload(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A detected failure and its time are still shown after a reload."""
    await _start_print(hass)
    await _tick(hass, freezer, 40)
    mock_detections(aioclient_mock, [box(0.9), box(0.8)])
    await _tick(hass, freezer, 12)
    assert hass.states.get(FAILURE).state == STATE_ON

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(FAILURE).state == STATE_ON
    assert hass.states.get(LAST_FAILURE).state != STATE_UNKNOWN


async def test_state_is_written_during_a_print(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """Every 30th frame is saved, as a delayed save would never happen."""
    await _start_print(hass)
    await _tick(hass, freezer, 30)
    saved = hass_storage[f"{DOMAIN}.{entry.entry_id}"]
    assert saved["data"]["state"]["lifetime_frame"] == 30


async def test_removing_the_entry_deletes_its_state(
    hass: HomeAssistant, entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """The saved state does not outlive the config entry."""
    key = f"{DOMAIN}.{entry.entry_id}"
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert key in hass_storage

    await hass.config_entries.async_remove(entry.entry_id)
    assert key not in hass_storage
