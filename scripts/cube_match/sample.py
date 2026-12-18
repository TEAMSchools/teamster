"""Draw filter combinations to check, and word the confidence they support.

A combination is one sheet with a value chosen for exactly 2 of its mapped
filters, the others left at their defaults. Every value of every single filter
is checked exhaustively elsewhere, so pairs are the next layer; they also keep
groups large enough to read, where setting every filter at once lands on a
handful of students.

Each draw is uniform over every two-filter combination of every sheet: a sheet
is picked in proportion to how many combinations it has. With n such draws and
no unexplained difference, the rule of three bounds the share of differing
combinations below 3 / n at 95% confidence, whatever the number of possible
combinations. Every single filter value is checked exhaustively elsewhere, so
no sheet or region needs a forced pick here, which would skew the draw.
"""

from __future__ import annotations

import itertools
import math
import random
from dataclasses import dataclass, field

from .dashfile import Sheet

# A combination landing on fewer students is redrawn and noted: its rates swing
# wildly and no stakeholder reads such a small cell.
MIN_STUDENTS = 10


@dataclass(frozen=True)
class Combo:
    """One sheet with chosen filter values; a filter left out stays at its default."""

    sheet: str
    values: dict[str, str] = field(default_factory=dict)

    def __hash__(self) -> int:
        return hash((self.sheet, tuple(sorted(self.values.items()))))


def _domains(sheet: Sheet, domains: dict[str, dict[str, list]]) -> dict[str, list]:
    mapped = {f.caption for f in sheet.filters if f.member and f.column}
    return {
        caption: list(values)
        for caption, values in domains.get(sheet.name, {}).items()
        if caption in mapped and values
    }


def _pairs(sheet: Sheet, domains: dict) -> list[tuple[str, str]]:
    return list(itertools.combinations(sorted(_domains(sheet, domains)), 2))


def possible(sheets: list[Sheet], domains: dict[str, dict[str, list]]) -> int:
    """Count every two-filter combination across the sheets."""
    total = 0
    for s in sheets:
        dom = _domains(s, domains)
        total += sum(len(dom[a]) * len(dom[b]) for a, b in _pairs(s, domains))
    return total


def _random(sheet: Sheet, domains: dict, rng: random.Random) -> Combo | None:
    dom = _domains(sheet, domains)
    pairs = _pairs(sheet, domains)
    if not pairs:
        return None
    a, b = rng.choice(pairs)
    return Combo(sheet.name, {a: str(rng.choice(dom[a])), b: str(rng.choice(dom[b]))})


def _every(sheets: list[Sheet], domains: dict) -> list[Combo]:
    out = []
    for s in sheets:
        dom = _domains(s, domains)
        for a, b in _pairs(s, domains):
            for va, vb in itertools.product(dom[a], dom[b]):
                out.append(Combo(s.name, {a: str(va), b: str(vb)}))
    return out


def draw(
    sheets: list[Sheet],
    domains: dict[str, dict[str, list]],
    n: int = 60,
    seed: int | None = None,
) -> list[Combo]:
    """Draw `n` distinct two-filter combinations, uniform over all of them.

    With `n` or fewer possible combinations, returns them all.

    Args:
        sheets: The sheets checked; skipped sheets are ignored.
        domains: Per sheet, each mapped filter's possible values.
        n: How many to draw.
        seed: Fixes the draw, for a rerun that must check the same sample.
    """
    live = [s for s in sheets if not s.skip and _pairs(s, domains)]
    if possible(live, domains) <= n:
        return _every(live, domains)
    # trunk-ignore(bandit/B311): seeded sampling for a reproducible check, not security
    rng = random.Random(seed)
    slots = []
    for s in live:
        dom = _domains(s, domains)
        slots += [(s, a, b, len(dom[a]) * len(dom[b])) for a, b in _pairs(s, domains)]
    weights = [w for *_, w in slots]
    picked: dict[Combo, None] = {}
    attempts = 0
    while len(picked) < n and attempts < n * 50:
        s, a, b, _ = rng.choices(slots, weights=weights)[0]
        dom = _domains(s, domains)
        picked[
            Combo(s.name, {a: str(rng.choice(dom[a])), b: str(rng.choice(dom[b]))})
        ] = None
        attempts += 1
    return list(picked)


def redraw(
    combo: Combo,
    students: int,
    sheets: list[Sheet],
    domains: dict[str, dict[str, list]],
    rng: random.Random,
) -> Combo | None:
    """Return a new combination on the same sheet when `combo` is too small, else None."""
    if students >= MIN_STUDENTS:
        return None
    sheet = next(s for s in sheets if s.name == combo.sheet)
    return _random(sheet, domains, rng) or combo


def confidence_line(n: int, unexplained: int, exhaustive: bool = False) -> str:
    """Word what the sample supports."""
    if unexplained:
        return (
            f"Not validated: {unexplained} of {n} sampled combinations differ with "
            "no rule explaining them."
        )
    if exhaustive and n == 0:
        return "No two-filter combinations to check: no sheet has 2 mapped filters."
    if exhaustive:
        return f"All {n} two-filter combinations checked; none differ."
    bound = math.ceil(300 / n) if n else 100
    return (
        f"At 95% confidence, fewer than {bound}% of two-filter combinations of "
        f"{MIN_STUDENTS} or more students differ."
    )
