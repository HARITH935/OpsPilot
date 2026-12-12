"""From scores to alarms and their reasons: the threshold, three breaches in a row, and blame relative to normal."""

import numpy as np
import pytest

from opspilot_detector.detector import Detector, alarms

COLUMNS = ["svc.steady", "svc.sawtooth", "svc.third"]


def normal_errors(windows: int = 1000, seed: int = 0) -> np.ndarray:
    """Per-feature errors on normal windows: the sawtooth feature is always rebuilt 20× worse than the others."""
    rng = np.random.default_rng(seed)
    return np.abs(rng.normal(0, 1, (windows, 3))) * np.array([0.001, 0.02, 0.001])


def test_the_threshold_is_the_995th_percentile_of_the_validation_scores() -> None:
    errors = normal_errors()
    detector = Detector.calibrate("svc", COLUMNS, errors)
    scores = errors.mean(axis=1)
    assert detector.threshold == pytest.approx(np.quantile(scores, 0.995))
    assert (scores > detector.threshold).sum() == 5  # 0.5 % of 1,000 normal windows are above the line
    assert (detector.quantile, detector.consecutive, detector.newest_steps) == (0.995, 3, 4)
    assert detector.normal_feature_error == pytest.approx(errors.mean(axis=0).tolist())


def test_the_alarm_needs_three_breaches_in_a_row() -> None:
    line = 1.0
    scores = np.array([2, 2, 0, 2, 2, 2, 2, 0, 2], dtype=float)
    assert alarms(scores, line).tolist() == [False, False, False, False, False, True, True, False, False]
    assert alarms(scores, line, consecutive=1).tolist() == (scores > line).tolist()


def test_a_missing_score_breaks_the_run() -> None:
    scores = np.array([2, 2, np.nan, 2, 2, 2], dtype=float)  # a window with a gap has no score
    assert alarms(scores, 1.0).tolist() == [False, False, False, False, False, True]


def test_exactly_on_the_line_is_not_a_breach() -> None:
    assert not alarms(np.array([1.0, 1.0, 1.0]), 1.0).any()


def test_blame_goes_to_the_feature_furthest_above_its_own_normal() -> None:
    detector = Detector.calibrate("svc", COLUMNS, normal_errors())
    normal = np.array(detector.normal_feature_error)
    window = normal * np.array([10.0, 1.5, 1.0])  # steady is 10× its usual; sawtooth only 1.5×, but bigger in raw terms
    assert window[1] > window[0]  # a raw comparison would blame the sawtooth
    top = detector.top_signals(window)
    assert [s.column for s in top] == ["svc.steady", "svc.sawtooth", "svc.third"]
    assert top[0].ratio == pytest.approx(10.0) and top[0].error == pytest.approx(window[0])
    assert top[0].normal == pytest.approx(normal[0])
    assert len(detector.top_signals(window, k=1)) == 1


def test_a_detector_from_before_newest_step_scoring_is_refused() -> None:
    # Its threshold was set on whole-window scores; read with newest-step scores it would be the wrong line
    old = Detector.calibrate("svc", COLUMNS, normal_errors()).model_dump()
    del old["newest_steps"]
    with pytest.raises(ValueError, match="newest_steps"):
        Detector.model_validate(old)


def test_the_detector_survives_a_trip_to_json() -> None:
    detector = Detector.calibrate("svc", COLUMNS, normal_errors())
    again = Detector.model_validate_json(detector.model_dump_json())
    assert again == detector
    scores = np.array([0.0, 1.0, 1.0, 1.0])
    assert np.array_equal(again.alarms(scores), detector.alarms(scores))


def test_a_feature_rebuilt_perfectly_does_not_divide_by_zero() -> None:
    errors = normal_errors()
    errors[:, 2] = 0.0  # never any error on normal data
    detector = Detector.calibrate("svc", COLUMNS, errors)
    assert detector.normal_feature_error[2] > 0
    top = detector.top_signals(np.array([0.0, 0.0, 0.01]))
    assert top[0].column == "svc.third" and np.isfinite(top[0].ratio)


def test_bad_input_is_refused() -> None:
    with pytest.raises(ValueError, match=r"expected \(windows, 3\)"):
        Detector.calibrate("svc", COLUMNS, np.zeros((10, 2)))
    with pytest.raises(ValueError, match=r"expected \(windows, 3\)"):
        Detector.calibrate("svc", COLUMNS, np.zeros((0, 3)))
    detector = Detector.calibrate("svc", COLUMNS, normal_errors())
    with pytest.raises(ValueError, match="expected 3 errors"):
        detector.top_signals(np.zeros(2))
    with pytest.raises(ValueError, match="one value per column"):
        Detector(
            service="s",
            columns=["a"],
            threshold=1,
            quantile=0.9,
            consecutive=3,
            newest_steps=4,
            normal_feature_error=[1, 2],
        )
    with pytest.raises(ValueError, match="above 0"):
        Detector(
            service="s",
            columns=["a"],
            threshold=1,
            quantile=0.9,
            consecutive=3,
            newest_steps=4,
            normal_feature_error=[0.0],
        )
    with pytest.raises(ValueError):
        Detector(
            service="s",
            columns=["a"],
            threshold=1,
            quantile=1.5,
            consecutive=3,
            newest_steps=4,
            normal_feature_error=[1.0],
        )
    with pytest.raises(ValueError, match="newest_steps"):
        Detector(
            service="s",
            columns=["a"],
            threshold=1,
            quantile=0.9,
            consecutive=3,
            newest_steps=0,
            normal_feature_error=[1.0],
        )
    with pytest.raises(ValueError, match="at least 1"):
        alarms(np.array([1.0]), 0.5, consecutive=0)
