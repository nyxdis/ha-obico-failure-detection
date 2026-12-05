"""Failure scoring over a series of Obico ML results.

One frame says little: the model reports boxes with a confidence each, and a
healthy print produces the occasional false box. Obico therefore smooths the
per-frame score over time and compares it with the printer's own baseline.
This module is that calculation, free of Home Assistant so it can be tested
on its own.

Terms, per checked frame:

* ``p_sum``: sum of the confidences of all boxes in the frame.
* ``ewm_mean``: exponentially weighted mean of ``p_sum`` (span 12 frames).
* ``rolling_mean_short``: mean over roughly the last 310 frames of this print.
* ``rolling_mean_long``: mean over roughly the last 7200 frames, across prints:
  the baseline of this camera and printer.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Final

EWM_ALPHA: Final = 2 / (12 + 1)
ROLLING_WINDOW_SHORT: Final = 310
ROLLING_WINDOW_LONG: Final = 7200
# No verdict before this many frames of a print: the means are not settled.
WARM_UP_FRAMES: Final = 30
THRESHOLD_LOW: Final = 0.38
THRESHOLD_HIGH: Final = 0.78
# The warning threshold never drops below this.
WARNING_FLOOR: Final = 0.33
ROLLING_MEAN_SHORT_MULTIPLE: Final = 3.8
# The failure threshold is this multiple of the warning threshold.
ESCALATING_FACTOR: Final = 1.75


@dataclass
class DetectorState:
    """What is carried from one frame to the next."""

    current_frame: int = 0
    lifetime_frame: int = 0
    ewm_mean: float = 0.0
    rolling_mean_short: float = 0.0
    rolling_mean_long: float = 0.0

    def reset_for_print(self) -> None:
        """Forget the running print.

        The long rolling mean and the lifetime frame count are kept: they
        describe what this camera normally looks like, across prints.
        """
        self.current_frame = 0
        self.ewm_mean = 0.0
        self.rolling_mean_short = 0.0

    def as_dict(self) -> dict[str, Any]:
        """Return the state for storage."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DetectorState:
        """Rebuild the state from storage, ignoring unknown keys."""
        state = cls()
        state.current_frame = int(data.get("current_frame", 0))
        state.lifetime_frame = int(data.get("lifetime_frame", 0))
        state.ewm_mean = float(data.get("ewm_mean", 0.0))
        state.rolling_mean_short = float(data.get("rolling_mean_short", 0.0))
        state.rolling_mean_long = float(data.get("rolling_mean_long", 0.0))
        return state


@dataclass(frozen=True)
class Verdict:
    """The outcome of one checked frame."""

    p_sum: float
    detections: int
    warmed_up: bool
    # ewm_mean minus the long-term baseline, scaled by the sensitivity.
    adjusted_ewm_mean: float | None = None
    rolling_mean_diff: float | None = None
    warning_threshold: float | None = None
    failure_threshold: float | None = None
    # 0..1: below 1/3 is fine, 1/3..2/3 is a warning, above 2/3 is a failure.
    confidence: float = 0.0
    failing: bool = False


def score_detections(detections: list[Any]) -> float:
    """Sum the confidences of an Obico ``detections`` list.

    Each detection is ``[label, confidence, [x, y, w, h]]``.
    """
    return float(sum(float(detection[1]) for detection in detections))


def _confidence(p: float, warning: float, failure: float) -> float:
    """Map ``p`` onto 0..1 with the thresholds at 1/3 and 2/3."""
    third = 1.0 / 3.0
    if p > failure:
        return min(
            1.0, max(2 * third, (p - failure) * third / (failure * 0.5) + 2 * third)
        )
    if p > warning:
        return min(
            2 * third, max(third, (p - warning) * third / (failure - warning) + third)
        )
    return min(third, max(0.0, p * third / warning))


def update(
    state: DetectorState, detections: list[Any], sensitivity: float = 1.0
) -> Verdict:
    """Feed one frame's detections into ``state`` and judge the print.

    Args:
        state: The running state; changed in place.
        detections: The ``detections`` list of the ML server's answer.
        sensitivity: Above 1 reports failures earlier, below 1 later.

    Returns:
        The verdict for this frame.
    """
    p_sum = score_detections(detections)
    state.current_frame += 1
    state.lifetime_frame += 1
    state.ewm_mean = p_sum * EWM_ALPHA + state.ewm_mean * (1 - EWM_ALPHA)
    short_window = (
        ROLLING_WINDOW_SHORT
        if state.current_frame >= ROLLING_WINDOW_SHORT
        else state.current_frame + 1
    )
    state.rolling_mean_short += (p_sum - state.rolling_mean_short) / short_window
    long_window = (
        ROLLING_WINDOW_LONG
        if state.lifetime_frame >= ROLLING_WINDOW_LONG
        else state.lifetime_frame + 1
    )
    state.rolling_mean_long += (p_sum - state.rolling_mean_long) / long_window

    if state.current_frame < WARM_UP_FRAMES:
        return Verdict(p_sum=p_sum, detections=len(detections), warmed_up=False)

    adjusted = (state.ewm_mean - state.rolling_mean_long) * sensitivity
    diff = (
        state.rolling_mean_short - state.rolling_mean_long
    ) * ROLLING_MEAN_SHORT_MULTIPLE
    warning = min(THRESHOLD_HIGH, max(WARNING_FLOOR, diff))
    failure = warning * ESCALATING_FACTOR
    failing = adjusted >= THRESHOLD_LOW and (
        adjusted >= THRESHOLD_HIGH or adjusted >= diff
    )
    return Verdict(
        p_sum=p_sum,
        detections=len(detections),
        warmed_up=True,
        adjusted_ewm_mean=adjusted,
        rolling_mean_diff=diff,
        warning_threshold=warning,
        failure_threshold=failure,
        confidence=_confidence(adjusted, warning, failure),
        failing=failing,
    )
