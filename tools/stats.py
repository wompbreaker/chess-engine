"""Statistics for deciding whether a change actually made the engine stronger.

A match result is noisy. Winning 52 games out of 100 means very little; the question is
always whether the difference is larger than the noise. These functions answer that in
the two standard ways: a confidence interval on the Elo difference, and a sequential
test that says "accept", "reject" or "keep playing" after every game.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

#: Standard SPRT error rates: a 5% chance of wrongly accepting, and of wrongly rejecting.
DEFAULT_ALPHA = 0.05
DEFAULT_BETA = 0.05


def elo_to_score(elo: float) -> float:
    """Expected score for a player ``elo`` points stronger."""
    return float(1.0 / (1.0 + 10.0 ** (-elo / 400.0)))


def score_to_elo(score: float) -> float:
    """Elo difference implied by ``score``, clamped to +/-800 at the extremes."""
    if score <= 0.0:
        return -800.0
    if score >= 1.0:
        return 800.0
    return -400.0 * math.log10(1.0 / score - 1.0)


@dataclass(frozen=True)
class MatchResult:
    """Wins, losses and draws from one side's point of view."""

    wins: int = 0
    losses: int = 0
    draws: int = 0

    @property
    def games(self) -> int:
        """Total number of games played."""
        return self.wins + self.losses + self.draws

    @property
    def score(self) -> float:
        """Fraction of points won, or 0.5 before any game is played."""
        if not self.games:
            return 0.5
        return (self.wins + 0.5 * self.draws) / self.games

    @property
    def elo(self) -> float:
        """Estimated Elo difference."""
        return score_to_elo(self.score)

    def elo_interval(self, confidence: float = 0.95) -> tuple[float, float]:
        """Confidence interval on the Elo difference, from the trinomial variance."""
        if self.games < 2:
            return (-800.0, 800.0)
        score = self.score
        variance = (self.wins + 0.25 * self.draws) / self.games - score * score
        if variance <= 0.0:
            return (self.elo, self.elo)
        # 1.96 standard errors for 95%; close enough for the usual confidence levels.
        z = 1.959964 if confidence >= 0.95 else 1.644854
        margin = z * math.sqrt(variance / self.games)
        return score_to_elo(max(0.0, score - margin)), score_to_elo(min(1.0, score + margin))

    def __str__(self) -> str:
        low, high = self.elo_interval()
        return (
            f"{self.wins}W {self.losses}L {self.draws}D  "
            f"score {self.score:.3f}  elo {self.elo:+.1f} [{low:+.1f}, {high:+.1f}]"
        )


def sprt_llr(result: MatchResult, elo0: float = 0.0, elo1: float = 5.0) -> float:
    """Log-likelihood ratio for "the gain is elo1" against "the gain is elo0".

    This is the generalised SPRT used for engine testing: it estimates the variance from
    the games played rather than assuming a draw rate up front.
    """
    if result.games < 2:
        return 0.0
    score = result.score
    variance = (result.wins + 0.25 * result.draws) / result.games - score * score
    if variance <= 0.0:
        variance = 1e-9
    s0 = elo_to_score(elo0)
    s1 = elo_to_score(elo1)
    return result.games * (s1 - s0) * (2.0 * score - s0 - s1) / (2.0 * variance)


def sprt_bounds(alpha: float = DEFAULT_ALPHA, beta: float = DEFAULT_BETA) -> tuple[float, float]:
    """Lower and upper decision thresholds for the log-likelihood ratio."""
    return math.log(beta / (1.0 - alpha)), math.log((1.0 - beta) / alpha)


def sprt_verdict(
    result: MatchResult,
    elo0: float = 0.0,
    elo1: float = 5.0,
    alpha: float = DEFAULT_ALPHA,
    beta: float = DEFAULT_BETA,
) -> str:
    """``"accept"``, ``"reject"`` or ``"continue"``."""
    llr = sprt_llr(result, elo0, elo1)
    lower, upper = sprt_bounds(alpha, beta)
    if llr >= upper:
        return "accept"
    if llr <= lower:
        return "reject"
    return "continue"
