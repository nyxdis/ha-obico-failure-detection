"""Constants for the Obico Failure Detection integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "obico_failure_detection"

CONF_HOST: Final = "host"
CONF_TOKEN: Final = "token"
CONF_CAMERA: Final = "camera_entity"
CONF_STATUS: Final = "status_entity"
CONF_ACTIVE_STATES: Final = "active_states"
CONF_HA_URL: Final = "home_assistant_url"
CONF_INTERVAL: Final = "interval"
CONF_SENSITIVITY: Final = "sensitivity"
CONF_LIGHT: Final = "light_entity"

DEFAULT_HOST: Final = "http://localhost:3333"
DEFAULT_ACTIVE_STATES: Final = ["printing", "running"]
DEFAULT_INTERVAL: Final = 10
DEFAULT_SENSITIVITY: Final = 1.0

# Minimum time between two failure events, as in Obico's own alerting.
FAILURE_COOLDOWN_SECONDS: Final = 60
REQUEST_TIMEOUT_SECONDS: Final = 30

EVENT_FAILURE_DETECTED: Final = "failure_detected"
