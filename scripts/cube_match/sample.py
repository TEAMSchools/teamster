"""Draw filter combinations to check, and word the confidence they support.

A combination is one sheet with a value chosen (or left at its default) for
each of the sheet's mapped filters. Every value of every single filter is
checked exhaustively elsewhere; sampling covers the combinations, which are too
many to check them all.

With n random draws and no unexplained difference, the rule of three bounds the
share of differing combinations below 3 / n at 95% confidence, whatever the
number of possible combinations. Spreading draws across sheets and regions does
not weaken that bound.
"""

from __future__ import annotations

import itertools
import math
import random
from dataclasses import dataclass, field

from .dashfile import Sheet

REGIONS = ("Newark", "Camden", "Miami", "Paterson")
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


def _options(sheet: Sheet, domains: dict[str, dict[str, list]]) -> dict[str, list]:
    mapped = {f.caption for f in sheet.filters if f.member and f.column}
    return {
        caption: [None, *values]
        for caption, values in domains.get(sheet.name, {}).items()
        if caption in mapped
    }


def possible(sheets: list[Sheet], domains: dict[str, dict[str, list]]) -> int:
    """Count every combination across the sheets, defaults included."""
    return sum(math.prod(len(v) for v in _options(s, domains).values()) for s in sheets)


def _random(sheet: Sheet, domains: dict, rng: random.Random, fixed=None) -> Combo:
    chosen = {}
    for caption, options in _options(sheet, domains).items():
        value = rng.choice(options)
        if value is not None:
            chosen[caption] = str(value)
    chosen.update(fixed or {})
    return Combo(sheet.name, chosen)


def _every(sheets: list[Sheet], domains: dict) -> list[Combo]:
    out = []
    for s in sheets:
        options = _options(s, domains)
        for picks in itertools.product(*options.values()):
            chosen = {
                c: str(v) for c, v in zip(options, picks, strict=True) if v is not None
            }
            out.append(Combo(s.name, chosen))
    return out


def draw(
    sheets: list[Sheet],
    domains: dict[str, dict[str, list]],
    n: int = 60,
    seed: int | None = None,
    regions: tuple[str, ...] = REGIONS,
) -> list[Combo]:
    """Draw `n` distinct combinations: at least one per sheet and per region.

    With fewer than `n` possible combinations, returns them all.

    Args:
        sheets: The sheets checked; skipped sheets are ignored.
        domains: Per sheet, each mapped filter's possible values.
        n: How many to draw.
        seed: Fixes the draw, for a rerun that must check the same sample.
        regions: Each gets at least one combination on a sheet with a Region
            filter.
    """
    live = [s for s in sheets if not s.skip]
    if possible(live, domains) <= n:
        return _every(live, domains)
    rng = random.Random(seed)
    picked: dict[Combo, None] = {}
    for s in live:
        picked[_random(s, domains, rng)] = None
    with_region = [s for s in live if "Region" in _options(s, domains)]
    for region in regions:
        if with_region and not any(c.values.get("Region") == region for c in picked):
            s = rng.choice(with_region)
            picked[_random(s, domains, rng, fixed={"Region": region})] = None
    attempts = 0
    while len(picked) < n and attempts < n * 50:
        picked[_random(rng.choice(live), domains, rng)] = None
        attempts += 1
    return list(picked)[:n]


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
    return _random(sheet, domains, rng)


def confidence_line(n: int, unexplained: int, exhaustive: bool = False) -> str:
    """Word what the sample supports."""
    if unexplained:
        return (
            f"Not validated: {unexplained} of {n} sampled combinations differ with "
            "no rule explaining them."
        )
    if exhaustive:
        return f"All {n} filter combinations checked; none differ."
    bound = math.ceil(300 / n) if n else 100
    return (
        f"At 95% confidence, fewer than {bound}% of filter combinations of "
        f"{MIN_STUDENTS} or more students differ."
    )
