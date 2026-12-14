"""Charts of a finished tournament, drawn by tools/tournament.py.

Needs matplotlib, which is in the ``dev`` dependency group.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

from matplotlib.axes import Axes
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.figure import Figure

from engine.stats import MatchResult

if TYPE_CHECKING:
    from tournament import Step

SURFACE = "#ffffff"
INK = "#191919"
MUTED = "#666666"
GRID = "#e7e7e7"
BASELINE = "#c2c2c2"
BLUE = "#257de0"
RED = "#ec4647"
NEUTRAL = "#efefef"

# (key, legend label, fill, label ink)
OUTCOMES = (
    ("wins", "win", BLUE, SURFACE),
    ("draws", "draw", "#d4d4d4", INK),
    ("losses", "loss", RED, SURFACE),
)
ENDINGS = (
    ("checkmate", "checkmate", "#6a4ce2", SURFACE),
    ("adjudication", "adjudication", "#00b894", INK),
    ("rule", "draw by rule", "#f2a600", INK),
    ("forfeit", "time, crash or illegal move", "#ee7fac", INK),
    ("unknown", "no reason recorded", "#d4d4d4", INK),
)


def save_plots(  # noqa: PLR0913
    path: Path,
    *,
    names: list[str],
    games: list[tuple[str, str, str]],
    table: dict[str, MatchResult],
    points: dict[tuple[str, str], float],
    endings: list[tuple[str, str, str, str]],
) -> None:
    """Write the four panels to ``path``, entrants in the order of ``names``."""
    count = len(names)
    size = (2 * max(7.0, 0.65 * count + 2), 2 * max(5.0, 0.55 * count + 1.5))
    figure = Figure(figsize=size, layout="constrained", facecolor=SURFACE)
    figure.suptitle(f"Tournament results, {len(games)} games", color=INK, fontsize=15)
    (elo, outcomes), (heatmap, ended) = figure.subplots(2, 2)

    _elo_panel(elo, names, table)
    _outcome_panel(outcomes, names, table)
    _head_to_head_panel(heatmap, names, games, points)
    _ending_panel(ended, names, endings)
    figure.savefig(path, dpi=120)


def _style(axes: Axes, title: str, names: list[str]) -> None:
    axes.set_title(title, color=INK, loc="left", pad=38)
    axes.set_xticks(range(len(names)), names, rotation=45 if len(names) > 8 else 0)
    axes.set_xlim(-0.6, len(names) - 0.4)
    axes.tick_params(colors=MUTED, length=0)
    for side, spine in axes.spines.items():
        spine.set_visible(side == "bottom")
        spine.set_color(BASELINE)


def _elo_panel(axes: Axes, names: list[str], table: dict[str, MatchResult]) -> None:
    _style(axes, "Elo against the field (95% interval)", names)
    axes.yaxis.grid(True, color=GRID, linewidth=0.8)
    axes.set_axisbelow(True)
    axes.axhline(0, color=BASELINE, linewidth=1.2)
    for x, name in enumerate(names):
        result = table[name]
        low, high = result.elo_interval()
        axes.vlines(x, low, high, color=BLUE, linewidth=2)
        axes.plot(x, result.elo, "o", color=BLUE, markersize=9, markeredgecolor=SURFACE)
        # score_to_elo clamps: a clean sweep has no finite Elo difference.
        if result.elo >= 800:
            label = "≥ +800"
        elif result.elo <= -800:
            label = "≤ -800"
        else:
            label = f"{round(result.elo):+d}"  # an int has no "-0"
        axes.annotate(
            label,
            (x, result.elo),
            xytext=(7, 0),
            textcoords="offset points",
            va="center",
            color=INK,
            fontsize=9,
        )
    axes.margins(y=0.08)


def _stacked_bars(
    axes: Axes,
    names: list[str],
    series: tuple[tuple[str, str, str, str], ...],
    counts: dict[str, Counter[str]],
) -> None:
    """One bar per entrant, split into the share of its games in each series."""
    bottoms = [0.0] * len(names)
    present = [item for item in series if any(counts[name][item[0]] for name in names)]
    for key, label, fill, ink in present:
        shares = [100 * counts[name][key] / max(1, counts[name].total()) for name in names]
        axes.bar(
            range(len(names)),
            shares,
            bottom=bottoms,
            width=0.7,
            color=fill,
            edgecolor=SURFACE,
            linewidth=1.5,
            label=label,
        )
        for x, share in enumerate(shares):
            if share >= 8:
                middle = bottoms[x] + share / 2
                axes.text(x, middle, f"{share:.0f}%", ha="center", va="center", color=ink, size=8)
            bottoms[x] += share
    axes.set_ylim(0, 100)
    axes.set_yticks([])
    axes.legend(
        loc="lower left",
        bbox_to_anchor=(0, 1.035),
        ncols=len(present),
        frameon=False,
        labelcolor=MUTED,
        fontsize=9,
        borderaxespad=0.2,
    )


def _outcome_panel(axes: Axes, names: list[str], table: dict[str, MatchResult]) -> None:
    _style(axes, "Wins, draws and losses", names)
    counts = {
        name: Counter(wins=table[name].wins, draws=table[name].draws, losses=table[name].losses)
        for name in names
    }
    _stacked_bars(axes, names, OUTCOMES, counts)
    for x, name in enumerate(names):
        _above_bar(axes, x, f"n={table[name].games}")


def _ending_panel(axes: Axes, names: list[str], endings: list[tuple[str, str, str, str]]) -> None:
    _style(axes, "How each entrant's games ended", names)
    counts: dict[str, Counter[str]] = {name: Counter() for name in names}
    forfeited: Counter[str] = Counter()
    for white, black, result, ending in endings:
        counts[white][ending] += 1
        counts[black][ending] += 1
        if ending == "forfeit" and result != "1/2-1/2":
            forfeited[black if result == "1-0" else white] += 1
    _stacked_bars(axes, names, ENDINGS, counts)
    # A forfeit shows in both players' bars, so say whose fault it was.
    for x, name in enumerate(names):
        if forfeited[name]:
            _above_bar(axes, x, f"forfeited {forfeited[name]}")


def _above_bar(axes: Axes, x: int, text: str) -> None:
    axes.annotate(
        text,
        (x, 100),
        xytext=(0, 3),
        textcoords="offset points",
        ha="center",
        color=MUTED,
        fontsize=8,
    )


def _head_to_head_panel(
    axes: Axes,
    names: list[str],
    games: list[tuple[str, str, str]],
    points: dict[tuple[str, str], float],
) -> None:
    played = Counter(frozenset((white, black)) for white, black, _ in games)
    scores = []
    for y, row in enumerate(names):
        cells = []
        for x, column in enumerate(names):
            total = 0 if row == column else played[frozenset((row, column))]
            if not total:
                cells.append(float("nan"))
                continue
            score = points[(row, column)] / total
            cells.append(score)
            axes.text(
                x,
                y,
                f"{points[(row, column)]:g}/{total}",
                ha="center",
                va="center",
                size=8,
                color=SURFACE if abs(score - 0.5) > 0.3 else INK,
            )
        scores.append(cells)

    colours = LinearSegmentedColormap.from_list("score", [RED, NEUTRAL, BLUE])
    image = axes.imshow(scores, cmap=colours, vmin=0, vmax=1, aspect="auto")
    _style(axes, "Head to head: points of row against column", names)
    axes.set_yticks(range(len(names)), names)
    axes.spines["bottom"].set_visible(False)
    bar = axes.figure.colorbar(image, ax=axes, ticks=[0, 0.5, 1], shrink=0.7)
    bar.ax.set_yticklabels(["0%", "50%", "100%"])
    bar.ax.tick_params(colors=MUTED, length=0)
    bar.outline.set_visible(False)


# --- Progression ------------------------------------------------------------------------------


def save_progression(
    path: Path, *, steps: list[Step], totals: list[tuple[str, float, float]]
) -> None:
    """Two panels: the Elo each release gained over the one before it, and the running total.

    ``steps`` are in chain order; ``totals`` comes from ``tournament.cumulative``.
    """
    width = max(11.0, 1.1 * len(steps) + 5)
    figure = Figure(figsize=(width, 5.2), layout="constrained", facecolor=SURFACE)
    games = sum(step.result.games for step in steps)
    figure.suptitle(
        f"Strength by release, {games} games, intervals are 95%", color=INK, fontsize=15
    )
    gains, total = figure.subplots(1, 2)
    _gain_panel(gains, steps)
    _total_panel(total, totals)
    figure.savefig(path, dpi=120)


def _elo_label(elo: float) -> str:
    if elo >= 800:
        return "≥ +800"
    if elo <= -800:
        return "≤ -800"
    return f"{round(elo):+d}"


def _gain_panel(axes: Axes, steps: list[Step]) -> None:
    names = [f"{step.newer}\nvs {step.older}" for step in steps]
    _style(axes, "Gain over the previous release", names)
    axes.yaxis.grid(True, color=GRID, linewidth=0.8)
    axes.set_axisbelow(True)
    axes.axhline(0, color=BASELINE, linewidth=1.2)
    axes.set_ylabel("Elo", color=MUTED)
    for x, step in enumerate(steps):
        low, high = step.elo_interval
        # Blue gained, red lost; the signed label carries the same meaning without colour.
        colour = BLUE if step.elo >= 0 else RED
        axes.bar(x, step.elo, width=0.6, color=colour, edgecolor=SURFACE, linewidth=1.5)
        axes.vlines(x, low, high, color=INK, linewidth=1.5)
        axes.hlines([low, high], x - 0.08, x + 0.08, color=INK, linewidth=1.5)
        axes.annotate(
            _elo_label(step.elo),
            (x, high if step.elo >= 0 else low),
            xytext=(0, 5 if step.elo >= 0 else -5),
            textcoords="offset points",
            ha="center",
            va="bottom" if step.elo >= 0 else "top",
            color=INK,
            fontsize=9,
        )
    axes.margins(y=0.12)


def _total_panel(axes: Axes, totals: list[tuple[str, float, float]]) -> None:
    names = [name for name, _, _ in totals]
    _style(axes, f"Elo above {names[0]}", names)
    axes.yaxis.grid(True, color=GRID, linewidth=0.8)
    axes.set_axisbelow(True)
    axes.axhline(0, color=BASELINE, linewidth=1.2)
    xs = range(len(totals))
    elos = [elo for _, elo, _ in totals]
    margins = [1.959964 * error for _, _, error in totals]
    axes.fill_between(
        xs,
        [e - m for e, m in zip(elos, margins, strict=True)],
        [e + m for e, m in zip(elos, margins, strict=True)],
        color=BLUE,
        alpha=0.15,
        linewidth=0,
    )
    axes.plot(xs, elos, color=BLUE, linewidth=2)
    axes.plot(xs, elos, "o", color=BLUE, markersize=8, markeredgecolor=SURFACE, markeredgewidth=2)
    for x, (elo, margin) in enumerate(zip(elos, margins, strict=True)):
        label = "0" if x == 0 else f"{round(elo):+d}\n±{round(margin)}"
        axes.annotate(
            label,
            (x, elo),
            xytext=(0, 9),
            textcoords="offset points",
            ha="center",
            va="bottom",
            color=INK,
            fontsize=9,
            linespacing=1.1,
        )
    axes.margins(y=0.15)
