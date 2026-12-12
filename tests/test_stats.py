"""Tests for the match statistics.

These are pure arithmetic, so they can be checked against values that are known exactly:
a 50% score is 0 Elo, a 76% score is about 200 Elo, and the SPRT bounds for the standard
5%/5% error rates are well known.
"""

import math

import pytest

from engine.stats import (
    MatchResult,
    elo_to_score,
    score_to_elo,
    sprt_bounds,
    sprt_llr,
    sprt_verdict,
)

# --- Elo conversions ------------------------------------------------------


def test_equal_strength_is_half_a_point():
    assert elo_to_score(0) == pytest.approx(0.5)
    assert score_to_elo(0.5) == pytest.approx(0.0)


@pytest.mark.parametrize("elo", [-400, -200, -50, 0, 50, 200, 400])
def test_elo_and_score_round_trip(elo):
    assert score_to_elo(elo_to_score(elo)) == pytest.approx(elo, abs=1e-6)


def test_known_elo_values():
    assert elo_to_score(200) == pytest.approx(0.7597, abs=1e-4)
    assert elo_to_score(-200) == pytest.approx(0.2403, abs=1e-4)
    assert score_to_elo(0.75) == pytest.approx(190.85, abs=0.1)


def test_extreme_scores_are_clamped():
    assert score_to_elo(0.0) == -800.0
    assert score_to_elo(1.0) == 800.0


def test_stronger_player_scores_more():
    assert elo_to_score(100) > elo_to_score(50) > elo_to_score(0)


# --- MatchResult ----------------------------------------------------------


def test_match_result_counts():
    result = MatchResult(wins=10, losses=4, draws=6)
    assert result.games == 20
    assert result.score == pytest.approx(0.65)
    assert result.elo > 0


def test_a_drawn_match_is_zero_elo():
    assert MatchResult(wins=5, losses=5, draws=10).elo == pytest.approx(0.0)


def test_all_draws_is_zero_elo():
    assert MatchResult(draws=50).score == 0.5


def test_empty_match_is_neutral():
    empty = MatchResult()
    assert empty.games == 0
    assert empty.score == 0.5
    assert empty.elo_interval() == (-800.0, 800.0)


def test_interval_brackets_the_estimate():
    result = MatchResult(wins=60, losses=40, draws=100)
    low, high = result.elo_interval()
    assert low < result.elo < high


def test_interval_narrows_with_more_games():
    few = MatchResult(wins=6, losses=4, draws=10).elo_interval()
    many = MatchResult(wins=60, losses=40, draws=100).elo_interval()
    assert (many[1] - many[0]) < (few[1] - few[0])


def test_match_result_renders_readably():
    text = str(MatchResult(wins=3, losses=1, draws=2))
    assert "3W 1L 2D" in text
    assert "elo" in text


# --- SPRT -----------------------------------------------------------------


def test_sprt_bounds_for_standard_error_rates():
    lower, upper = sprt_bounds(alpha=0.05, beta=0.05)
    assert lower == pytest.approx(math.log(0.05 / 0.95))
    assert upper == pytest.approx(math.log(0.95 / 0.05))
    assert lower < 0 < upper


def test_no_games_is_undecided():
    assert sprt_llr(MatchResult()) == 0.0
    assert sprt_verdict(MatchResult()) == "continue"


def test_a_strong_result_accepts():
    # Telling 0 Elo from 5 Elo genuinely needs around a thousand games.
    result = MatchResult(wins=400, losses=130, draws=470)
    assert sprt_llr(result, 0, 5) > 0
    assert sprt_verdict(result, 0, 5) == "accept"


def test_a_losing_result_rejects():
    result = MatchResult(wins=130, losses=400, draws=470)
    assert sprt_llr(result, 0, 5) < 0
    assert sprt_verdict(result, 0, 5) == "reject"


def test_a_convincing_but_short_match_is_still_undecided():
    """300 games at a 63% score is not yet enough to separate 0 Elo from 5 Elo."""
    result = MatchResult(wins=120, losses=40, draws=140)
    assert sprt_verdict(result, 0, 5) == "continue"


def test_wider_bounds_decide_sooner():
    result = MatchResult(wins=120, losses=40, draws=140)
    assert sprt_verdict(result, 0, 5) == "continue"
    assert sprt_verdict(result, 0, 50) == "accept"


def test_a_small_sample_stays_undecided():
    assert sprt_verdict(MatchResult(wins=3, losses=2, draws=5), 0, 5) == "continue"


def test_llr_grows_with_evidence():
    small = sprt_llr(MatchResult(wins=12, losses=4, draws=14), 0, 5)
    large = sprt_llr(MatchResult(wins=120, losses=40, draws=140), 0, 5)
    assert large > small


def test_verdict_is_one_of_three():
    for result in (
        MatchResult(),
        MatchResult(wins=1),
        MatchResult(wins=200, losses=10, draws=10),
        MatchResult(wins=10, losses=200, draws=10),
    ):
        assert sprt_verdict(result) in {"accept", "reject", "continue"}
