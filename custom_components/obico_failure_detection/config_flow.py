"""Config and options flow."""

from __future__ import annotations

from typing import Any

import aiohttp
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import NoURLAvailableError, get_url
import probatio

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
    DEFAULT_ACTIVE_STATES,
    DEFAULT_HOST,
    DEFAULT_INTERVAL,
    DEFAULT_SENSITIVITY,
    DOMAIN,
)

VALIDATE_TIMEOUT_SECONDS = 10


async def async_validate_server(
    hass: HomeAssistant, host: str, token: str
) -> str | None:
    """Return an error key if the ML server cannot be used, else ``None``."""
    session = async_get_clientsession(hass)
    base = host.rstrip("/")
    timeout = aiohttp.ClientTimeout(total=VALIDATE_TIMEOUT_SECONDS)
    try:
        async with session.get(f"{base}/hc/", timeout=timeout) as response:
            if response.status != 200:
                return "cannot_connect"
        # Without an image the server answers 400 or 422 to a valid token.
        async with session.get(
            f"{base}/p/",
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
        ) as response:
            if response.status in (401, 403):
                return "invalid_auth"
    except aiohttp.ClientError, TimeoutError:
        return "cannot_connect"
    return None


def _default_ha_url(hass: HomeAssistant) -> str:
    try:
        return get_url(hass, prefer_external=False)
    except NoURLAvailableError:
        return "http://homeassistant.local:8123"


class ObicoConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a printer to watch."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the ML server and the printer's entities."""
        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_CAMERA])
            self._abort_if_unique_id_configured()
            error = await async_validate_server(
                self.hass, user_input[CONF_HOST], user_input[CONF_TOKEN]
            )
            if error is None:
                data = dict(user_input)
                # The light can be changed later, so it lives in the options.
                light = data.pop(CONF_LIGHT, None)
                return self.async_create_entry(
                    title=data.pop(CONF_NAME),
                    data=data,
                    options={CONF_LIGHT: light} if light else {},
                )
            errors["base"] = error

        schema = probatio.Schema(
            {
                probatio.Required(CONF_NAME): selector.TextSelector(),
                probatio.Required(
                    CONF_HOST, default=DEFAULT_HOST
                ): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.URL)
                ),
                probatio.Required(CONF_TOKEN): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
                probatio.Required(CONF_CAMERA): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="camera")
                ),
                probatio.Required(CONF_STATUS): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=["sensor", "binary_sensor"])
                ),
                probatio.Required(
                    CONF_ACTIVE_STATES, default=DEFAULT_ACTIVE_STATES
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=DEFAULT_ACTIVE_STATES, multiple=True, custom_value=True
                    )
                ),
                probatio.Required(
                    CONF_HA_URL, default=_default_ha_url(self.hass)
                ): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.URL)
                ),
                probatio.Optional(CONF_LIGHT): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="light")
                ),
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> ObicoOptionsFlow:
        """Return the options flow."""
        return ObicoOptionsFlow()


class ObicoOptionsFlow(OptionsFlowWithReload):
    """Change how often and how strictly a printer is checked."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        schema = probatio.Schema(
            {
                probatio.Required(
                    CONF_INTERVAL, default=DEFAULT_INTERVAL
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=5,
                        max=300,
                        step=1,
                        unit_of_measurement="s",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                probatio.Required(
                    CONF_SENSITIVITY, default=DEFAULT_SENSITIVITY
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0.5,
                        max=1.5,
                        step=0.05,
                        mode=selector.NumberSelectorMode.SLIDER,
                    )
                ),
                probatio.Optional(CONF_LIGHT): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="light")
                ),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                schema, self.config_entry.options
            ),
        )
