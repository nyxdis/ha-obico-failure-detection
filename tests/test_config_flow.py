"""Config and options flow."""

from __future__ import annotations

from typing import Any

import aiohttp
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.obico_failure_detection.const import (
    CONF_INTERVAL,
    CONF_LIGHT,
    CONF_SENSITIVITY,
    DOMAIN,
)

from .conftest import CAMERA, ENTRY_DATA, HOST

USER_INPUT: dict[str, Any] = {CONF_NAME: "Printer", **ENTRY_DATA}


async def _submit(hass: HomeAssistant) -> Any:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    return await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)


async def test_user_flow(
    hass: HomeAssistant, printer: None, aioclient_mock: AiohttpClientMocker
) -> None:
    """A reachable server with a valid token creates the entry."""
    aioclient_mock.get(f"{HOST}/hc/", text="ok")
    aioclient_mock.get(f"{HOST}/p/", status=422, json={"detections": []})
    result = await _submit(hass)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Printer"
    assert result["data"] == ENTRY_DATA
    assert result["options"] == {}
    assert result["result"].unique_id == CAMERA


@pytest.mark.parametrize(
    ("health", "predict", "error"),
    [
        ({"status": 500}, {"status": 422}, "cannot_connect"),
        ({"exc": aiohttp.ClientError()}, {"status": 422}, "cannot_connect"),
        ({"exc": TimeoutError()}, {"status": 422}, "cannot_connect"),
        ({"text": "ok"}, {"status": 401}, "invalid_auth"),
        ({"text": "ok"}, {"status": 403}, "invalid_auth"),
    ],
)
async def test_user_flow_errors(
    hass: HomeAssistant,
    printer: None,
    aioclient_mock: AiohttpClientMocker,
    health: dict[str, Any],
    predict: dict[str, Any],
    error: str,
) -> None:
    """Server problems are shown, and the flow recovers once they are fixed."""
    aioclient_mock.get(f"{HOST}/hc/", **health)
    aioclient_mock.get(f"{HOST}/p/", **predict)
    result = await _submit(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{HOST}/hc/", text="ok")
    aioclient_mock.get(f"{HOST}/p/", status=422)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_with_light(
    hass: HomeAssistant, printer: None, aioclient_mock: AiohttpClientMocker
) -> None:
    """The optional light ends up in the options, where it can be changed."""
    aioclient_mock.get(f"{HOST}/hc/", text="ok")
    aioclient_mock.get(f"{HOST}/p/", status=422)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_LIGHT: "light.chamber"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == ENTRY_DATA
    assert result["options"] == {CONF_LIGHT: "light.chamber"}


async def test_camera_only_once(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """A camera cannot be watched twice."""
    result = await _submit(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_options_flow(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Options are stored and the entry reloads with them."""
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_INTERVAL: 5, CONF_SENSITIVITY: 1.2, CONF_LIGHT: "light.chamber"},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options == {
        CONF_INTERVAL: 5,
        CONF_SENSITIVITY: 1.2,
        CONF_LIGHT: "light.chamber",
    }
    assert entry.runtime_data is not None
