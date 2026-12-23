import pytest

from opspilot_evals.stats import mean_sd, median, overlap, wilson


def test_wilson_known_values():
    # 3 of 12: the textbook interval is about 8.9 % to 53.2 %
    low, high = wilson(3, 12)
    assert low == pytest.approx(0.0891, abs=0.002)
    assert high == pytest.approx(0.5323, abs=0.002)


def test_wilson_stays_inside_zero_and_one():
    assert wilson(0, 5)[0] == 0.0
    assert wilson(5, 5)[1] == 1.0
    assert 0.0 < wilson(0, 5)[1] < 1.0  # zero successes in 5 is still not "impossible"


def test_wilson_with_no_data_knows_nothing():
    assert wilson(0, 0) == (0.0, 1.0)


def test_wilson_refuses_nonsense():
    with pytest.raises(ValueError):
        wilson(6, 5)


def test_more_data_narrows_the_interval():
    narrow = wilson(30, 120)
    wide = wilson(3, 12)
    assert narrow[1] - narrow[0] < wide[1] - wide[0]


def test_overlap():
    assert overlap((0.1, 0.5), (0.4, 0.9))
    assert not overlap((0.1, 0.3), (0.4, 0.9))
    assert overlap((0.1, 0.4), (0.4, 0.9))  # touching counts: cannot be told apart


def test_median_and_mean_sd():
    assert median([]) is None
    assert median([3, 1, 2]) == 2
    assert mean_sd([]) == (None, None)
    assert mean_sd([4.0]) == (4.0, None)  # one run: no spread to show
    mean, sd = mean_sd([2.0, 4.0])
    assert mean == 3.0 and sd == pytest.approx(1.4142, abs=1e-3)
