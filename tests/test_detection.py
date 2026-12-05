"""The scoring must match the automation it replaces, value for value.

``automation_step`` below is a line-by-line transcription of the Jinja
templates of the "Bambu Lab - Spaghetti Detection" blueprint automation, which
kept its state in number entities.

There is one deliberate difference, in what a new print resets: the automation
also zeroed the long rolling mean, Obico's server does not (its
``PrinterPrediction.reset_for_new_print``), and neither does this integration.
``automation_reset`` therefore follows Obico.
"""

from __future__ import annotations

import random
from typing import Any

import pytest

from custom_components.obico_failure_detection.detection import (
    DetectorState,
    score_detections,
    update,
)


def new_numbers() -> dict[str, float]:
    """The number entities of the old integration, all starting at 0."""
    return dict.fromkeys(
        (
            "current_frame_number",
            "lifetime_frame_number",
            "ewm_mean",
            "adjusted_ewm_mean",
            "p",
            "normalized_p",
            "p_sum",
            "rolling_mean_diff",
            "rolling_mean_long",
            "rolling_mean_short",
            "thresh_warning",
            "thresh_failure",
        ),
        0.0,
    )


def automation_step(n: dict[str, float], detections: list[Any]) -> bool:
    """One run of the automation's detection branch; True if it would alert."""
    n["p_sum"] = float(sum(d[1] for d in detections))
    n["current_frame_number"] = n["current_frame_number"] + 1
    n["lifetime_frame_number"] = n["lifetime_frame_number"] + 1
    n["ewm_mean"] = n["p_sum"] * (2 / (12 + 1)) + n["ewm_mean"] * (1 - (2 / (12 + 1)))
    n["rolling_mean_short"] = n["rolling_mean_short"] + (
        n["p_sum"] - n["rolling_mean_short"]
    ) / (310 if n["current_frame_number"] >= 310 else n["current_frame_number"] + 1)
    n["rolling_mean_long"] = n["rolling_mean_long"] + (
        n["p_sum"] - n["rolling_mean_long"]
    ) / (7200 if n["lifetime_frame_number"] >= 7200 else n["lifetime_frame_number"] + 1)
    if n["current_frame_number"] < 30:
        return False
    n["adjusted_ewm_mean"] = n["ewm_mean"] - n["rolling_mean_long"]
    n["rolling_mean_diff"] = (n["rolling_mean_short"] - n["rolling_mean_long"]) * 3.8
    n["thresh_warning"] = min(0.78, max(0.33, n["rolling_mean_diff"]))
    n["thresh_failure"] = n["thresh_warning"] * 1.75
    n["p"] = n["ewm_mean"] - n["rolling_mean_long"]
    if n["p"] > n["thresh_failure"]:
        n["normalized_p"] = min(
            1.0,
            max(
                2.0 / 3.0,
                (
                    ((n["p"] - n["thresh_failure"]) * (1.0 - 2.0 / 3.0))
                    / (n["thresh_failure"] * 1.5 - n["thresh_failure"])
                )
                + 2.0 / 3.0,
            ),
        )
    elif n["p"] > n["thresh_warning"]:
        n["normalized_p"] = min(
            2.0 / 3.0,
            max(
                1.0 / 3.0,
                (
                    ((n["p"] - n["thresh_warning"]) * (2.0 / 3.0 - 1.0 / 3.0))
                    / (n["thresh_failure"] - n["thresh_warning"])
                )
                + 1.0 / 3.0,
            ),
        )
    else:
        n["normalized_p"] = min(
            1.0 / 3.0, max(0, (n["p"] * 1.0 / 3.0) / n["thresh_warning"])
        )
    if n["adjusted_ewm_mean"] < 0.38:
        return False
    return not (
        n["adjusted_ewm_mean"] < 0.78
        and n["adjusted_ewm_mean"] < n["rolling_mean_diff"]
    )


def automation_reset(n: dict[str, float]) -> None:
    """What a new print or an alert zeroes; the long mean is kept, as in Obico."""
    for key in (
        "current_frame_number",
        "ewm_mean",
        "rolling_mean_short",
        "normalized_p",
        "adjusted_ewm_mean",
        "p_sum",
    ):
        n[key] = 0.0


def frames(seed: int, count: int) -> list[list[Any]]:
    """A print that is mostly clean, with noise and a few bad stretches."""
    rng = random.Random(seed)
    result: list[list[Any]] = []
    bad_until = -1
    for index in range(count):
        if rng.random() < 0.004:
            bad_until = index + rng.randint(5, 80)
        if index <= bad_until:
            boxes = [rng.uniform(0.2, 0.95) for _ in range(rng.randint(1, 4))]
        elif rng.random() < 0.15:
            boxes = [rng.uniform(0.08, 0.3)]
        else:
            boxes = []
        result.append([["failure", confidence, [0, 0, 1, 1]] for confidence in boxes])
    return result


@pytest.mark.parametrize("seed", range(8))
def test_matches_the_automation(seed: int) -> None:
    """Every value agrees with the automation over long, mixed prints."""
    numbers = new_numbers()
    state = DetectorState()
    alerts = 0
    for index, detections in enumerate(frames(seed, 9000)):
        if index in (2500, 6000):  # a new print starts
            automation_reset(numbers)
            state.reset_for_print()
        expected_alert = automation_step(numbers, detections)
        verdict = update(state, detections)

        assert verdict.failing is expected_alert, f"frame {index}"
        assert state.current_frame == numbers["current_frame_number"]
        assert state.lifetime_frame == numbers["lifetime_frame_number"]
        assert state.ewm_mean == pytest.approx(numbers["ewm_mean"], abs=1e-12)
        assert state.rolling_mean_short == pytest.approx(
            numbers["rolling_mean_short"], abs=1e-12
        )
        assert state.rolling_mean_long == pytest.approx(
            numbers["rolling_mean_long"], abs=1e-12
        )
        assert verdict.p_sum == pytest.approx(numbers["p_sum"], abs=1e-12)
        if verdict.warmed_up:
            assert verdict.adjusted_ewm_mean == pytest.approx(numbers["p"], abs=1e-12)
            assert verdict.warning_threshold == pytest.approx(
                numbers["thresh_warning"], abs=1e-12
            )
            assert verdict.failure_threshold == pytest.approx(
                numbers["thresh_failure"], abs=1e-12
            )
            assert verdict.confidence == pytest.approx(
                numbers["normalized_p"], abs=1e-12
            )
        if expected_alert:
            alerts += 1
            automation_reset(numbers)
            state.reset_for_print()
    assert alerts > 0, "the test data never triggered an alert"


def test_no_verdict_while_warming_up() -> None:
    """The first frames of a print never alert, however bad they look."""
    state = DetectorState()
    for _ in range(29):
        verdict = update(state, [["failure", 0.99, [0, 0, 1, 1]]] * 3)
        assert not verdict.warmed_up
        assert not verdict.failing
        assert verdict.confidence == 0.0
    assert update(state, [["failure", 0.99, [0, 0, 1, 1]]] * 3).warmed_up


def test_clean_print_stays_quiet() -> None:
    """Frames without boxes give zero confidence."""
    state = DetectorState()
    for _ in range(400):
        verdict = update(state, [])
    assert verdict.confidence == 0.0
    assert not verdict.failing


def test_sensitivity_scales_the_verdict() -> None:
    """A higher sensitivity alerts where the default does not."""

    def run(sensitivity: float) -> bool:
        state = DetectorState()
        failing = False
        for index in range(200):
            boxes = [["failure", 0.33, [0, 0, 1, 1]]] if index >= 150 else []
            failing = failing or update(state, boxes, sensitivity).failing
        return failing

    assert not run(1.0)
    assert run(1.5)


def test_baseline_outlives_a_print() -> None:
    """A camera that always scores a little is not penalised in the next print."""
    noisy = [["failure", 0.3, [0, 0, 1, 1]]]
    state = DetectorState()
    for _ in range(3000):
        update(state, noisy)
    baseline = state.rolling_mean_long
    assert baseline == pytest.approx(0.3, abs=0.01)

    state.reset_for_print()
    assert state.rolling_mean_long == baseline
    assert state.lifetime_frame == 3000
    for _ in range(100):
        verdict = update(state, noisy)
    # The usual noise, judged against the baseline, is no reason to worry.
    assert verdict.adjusted_ewm_mean == pytest.approx(0.0, abs=0.01)
    assert verdict.confidence == pytest.approx(0.0, abs=0.01)


def test_state_round_trip() -> None:
    """The state survives storage, and bad storage falls back to zero."""
    state = DetectorState()
    for _ in range(40):
        update(state, [["failure", 0.5, [0, 0, 1, 1]]])
    assert DetectorState.from_dict(state.as_dict()) == state
    assert DetectorState.from_dict({}) == DetectorState()


def test_score_detections() -> None:
    """The score is the sum of the box confidences."""
    assert score_detections([]) == 0.0
    assert score_detections(
        [["failure", 0.25, [0, 0, 1, 1]], ["failure", 0.5, [0, 0, 1, 1]]]
    ) == pytest.approx(0.75)
