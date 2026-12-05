"""Shared fixtures: a printer with a camera and a fake Obico ML server."""

from __future__ import annotations

from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.obico_failure_detection.const import (
    CONF_ACTIVE_STATES,
    CONF_CAMERA,
    CONF_HA_URL,
    CONF_HOST,
    CONF_STATUS,
    CONF_TOKEN,
    DOMAIN,
)

HOST = "http://ml.test:3333"
HA_URL = "http://ha.test:8123"
CAMERA = "camera.printer"
STATUS = "sensor.printer_status"
PICTURE = "/api/camera_proxy/camera.printer?token=abc"

ENTRY_DATA: dict[str, Any] = {
    CONF_HOST: HOST,
    CONF_TOKEN: "test-token",
    CONF_CAMERA: CAMERA,
    CONF_STATUS: STATUS,
    CONF_ACTIVE_STATES: ["printing"],
    CONF_HA_URL: HA_URL,
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load the integration under test."""


@pytest.fixture
def printer(hass: HomeAssistant) -> None:
    """A printer that is idle, with a camera."""
    hass.states.async_set(CAMERA, "idle", {"entity_picture": PICTURE})
    hass.states.async_set(STATUS, "idle")


def mock_detections(
    aioclient_mock: AiohttpClientMocker, detections: list[Any], status: int = 200
) -> None:
    """Make the fake ML server answer every check with ``detections``."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{HOST}/p/", json={"detections": detections}, status=status)


def box(confidence: float) -> list[Any]:
    """One detection as the ML server reports it."""
    return ["failure", confidence, [100.0, 100.0, 50.0, 50.0]]


@pytest.fixture
async def entry(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    printer: None,
    aioclient_mock: AiohttpClientMocker,
) -> MockConfigEntry:
    """A set-up config entry."""
    mock_detections(aioclient_mock, [])
    config_entry = MockConfigEntry(
        domain=DOMAIN, title="Printer", data=ENTRY_DATA, unique_id=CAMERA
    )
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return config_entry
