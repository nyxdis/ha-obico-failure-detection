# Obico Failure Detection for Home Assistant

[![HACS Default](https://img.shields.io/badge/HACS-Default-blue?logo=homeassistantcommunitystore&logoColor=ccc)](https://hacs.xyz)
[![CI](https://github.com/nyxdis/ha-obico-failure-detection/actions/workflows/ci.yml/badge.svg)](https://github.com/nyxdis/ha-obico-failure-detection/actions/workflows/ci.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/nyxdis/ha-obico-failure-detection/badge)](https://scorecard.dev/viewer/?uri=github.com/nyxdis/ha-obico-failure-detection)

Watches a 3D printer's camera while it prints and tells Home Assistant when the
print has failed ("spaghetti"). The images are judged by a self-hosted
[Obico](https://www.obico.io/) ML server on your own network; nothing is sent
to a cloud service.

It works with any printer that has a camera entity and an entity that says
whether a print is running, for example through ha-bambulab, Moonraker,
OctoPrint or PrusaLink.

## How it works

While the print status entity is in one of the "printing" states, the
integration asks the ML server about the current camera image every few
seconds. One image says little, so the result is smoothed the way Obico itself
does it: a short-term mean is compared with the printer's long-term baseline,
and the first 30 images of a print never raise an alert.

When a failure is detected, the integration turns a binary sensor on and fires
an event entity. What happens next (pausing the print, a phone notification)
is up to your automations.

## Requirements

- Home Assistant 2026.10 or later.
- A running Obico ML server (`ml_api`), which must be able to fetch the camera
  image from Home Assistant over HTTP.

## Installation

### With HACS

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=nyxdis&repository=ha-obico-failure-detection&category=integration)

1. Select the button above, or search for Obico Failure Detection in HACS.
2. Download the integration. The latest release is selected automatically.
3. Restart Home Assistant.

### By hand

1. Download the source code (zip) of the
   [latest release](https://github.com/nyxdis/ha-obico-failure-detection/releases/latest)
   and unpack it.
2. Copy its `custom_components/obico_failure_detection` folder into the
   `custom_components` folder of your Home Assistant configuration (next to
   `configuration.yaml`; create the folder if it does not exist).
3. Restart Home Assistant.

## Setup

Select the button below, or go to Settings > Devices & services > Add
integration > Obico Failure Detection, and fill in:

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=obico_failure_detection)

| Field | What to enter |
|---|---|
| Name | A name for the printer. It becomes the device name. |
| ML server URL | Base URL of the ML server, e.g. `http://192.168.1.20:3333`. |
| ML server token | The server's `ML_API_TOKEN`. |
| Camera | The printer's camera entity. |
| Print status entity | The entity that tells whether a print is running. |
| States that mean printing | The states of that entity during a print, e.g. `printing`. |
| Home Assistant URL for the ML server | The address under which the ML server reaches Home Assistant. |
| Printer light | Optional. Turned on when printing starts and before each check if it is off. |

Entering one of the printing states counts as a new or resumed print: the
print's counters start again and a standing failure is cleared.

The options (Configure on the integration's page) set the time between checks
(10 seconds by default, which is what Obico's thresholds are tuned for), the
sensitivity, and the printer light.

## Entities

| Entity | Meaning |
|---|---|
| Failure detected (binary sensor) | On from a detected failure until printing resumes or a new print starts. |
| Failure (event) | Fires once per detected failure, with the confidence as an attribute. |
| Failure confidence (sensor) | 0 to 100 %. Below 33 % is fine, 33 to 66 % is a warning, above 66 % is a failure. |
| Raw score (sensor) | Sum of the confidences of all boxes in the last image. |
| Last check, Last failure (sensors) | Timestamps. |
| Detection (switch) | Turns the scheduled checks off and on. |
| Check now (button) | Checks the camera once, printing or not. The result counts like a scheduled check. |

The values behind the verdict (means, thresholds, frame counts) are available
as diagnostic sensors, disabled by default.

An alert follows the smoothed score, not the confidence percentage, so the
confidence can still be in the warning range when a failure is reported.

## Example automation

```yaml
triggers:
  - trigger: state
    entity_id: event.printer_failure
    not_from: unavailable
    not_to: unavailable
actions:
  - action: button.press
    target:
      entity_id: button.printer_pause
  - action: notify.mobile_app_phone
    data:
      title: Print failure detected
      message: "Confidence: {{ states('sensor.printer_failure_confidence') }} %"
```

The two `unavailable` lines keep the automation from running when the entity is
briefly unavailable while the integration reloads.

## Development

```sh
uv sync
uv run ruff format . && uv run ruff check .
uv run mypy
uv run pytest
```

`tests/test_detection.py` replays long simulated prints through this
integration and through a transcription of the blueprint automation it
replaces, and requires every value to agree. The one deliberate difference is
that the long-term baseline is kept across prints, as Obico's own server does;
the blueprint reset it at every print start.

## Credits and licence

The scoring follows the failure detection of
[Obico](https://github.com/TheSpaghettiDetective/obico-server) as carried over
to Home Assistant by
[nberktumer's spaghetti detection blueprint](https://github.com/nberktumer/ha-bambu-lab-p1-spaghetti-detection).
This project is not affiliated with Obico.

Licensed under the GNU General Public License v3.0 or later; see `LICENSE`.
