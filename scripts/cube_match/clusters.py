"""Group a sheet's unexplained cells by shape, and drill one cluster to students.

The shape is the first clue to a cause: every cell off points at the mapping, a
constant gap at a definition, one school or one window at membership or source
data. Labels and drill samples stay in the terminal; only counts are written.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from .compare import Cell
from .dashfile import Sheet
from .rules import StudentDiff

DRILL_SAMPLE = 20
MATCHING_SAMPLE = 30


@dataclass
class Cluster:
    """Cells that differ the same way.

    Attributes:
        label: The shape, in plain words.
        sheet: The sheet they are on.
        cells: The cells.
    """

    label: str
    sheet: str
    cells: list[Cell] = field(default_factory=list)


def _lower(key: tuple) -> tuple:
    return tuple(str(v).lower() if v is not None else None for v in key)


def group(sheet: Sheet, cells: list[Cell]) -> list[Cluster]:
    """Return clusters of the cells that do not match, most telling first."""
    off = [c for c in cells if c.status != "match"]
    if not off:
        return []
    if len(off) == len(cells) and len(off) > 1:
        return [Cluster("every cell off", sheet.name, off)]
    found: list[Cluster] = []

    dash_only = [c for c in off if c.status == "dashboard_only"]
    cube_only = [c for c in off if c.status == "cube_only"]
    cube_by_lower = {}
    for c in cube_only:
        cube_by_lower.setdefault(_lower(c.key), []).append(c)
    case_pairs = []
    for d in dash_only:
        for c in cube_by_lower.get(_lower(d.key), []):
            if c.key != d.key:
                case_pairs += [d, c]
    if case_pairs:
        found.append(Cluster("keys differ only by case", sheet.name, case_pairs))
    rest = [c for c in off if c not in case_pairs]

    zero = [c for c in rest if c.status == "zero_vs_blank"]
    if zero:
        found.append(Cluster("0 vs blank", sheet.name, zero))
    rest = [c for c in rest if c not in zero]
    if not rest:
        return found

    for i, key in enumerate(sheet.keys):
        values = {c.key[i] for c in rest}
        if len(values) == 1 and len(rest) > 1:
            found.append(Cluster(f"one {key}: {values.pop()}", sheet.name, rest))
            return found

    gaps = {
        round(c.cube - c.dashboard, 6)
        for c in rest
        if c.cube is not None and c.dashboard is not None
    }
    if (
        len(gaps) == 1
        and len(rest) > 1
        and all(c.cube is not None and c.dashboard is not None for c in rest)
    ):
        found.append(Cluster(f"constant gap of {gaps.pop()}", sheet.name, rest))
        return found

    if sheet.keys:
        by_first: dict = {}
        for c in rest:
            by_first.setdefault(c.key[0], []).append(c)
        scattered = []
        for value, group_cells in by_first.items():
            if len(group_cells) > 1:
                found.append(
                    Cluster(f"{sheet.keys[0]}: {value}", sheet.name, group_cells)
                )
            else:
                scattered += group_cells
        if scattered:
            found.append(Cluster("scattered", sheet.name, scattered))
    else:
        found.append(Cluster("scattered", sheet.name, rest))
    return found


def drill(
    cluster: Cluster,
    diffs: list[StudentDiff],
    n: int = DRILL_SAMPLE,
    seed: int | None = None,
) -> dict:
    """Count the differing students behind a cluster's cells, and sample a few.

    Returns `{dashboard_only, cube_only, value_differs, sample}`; the sample is
    student identifiers for the terminal only.
    """
    keys = {tuple(str(v) for v in c.key) for c in cluster.cells}
    mine = [d for d in diffs if tuple(str(v) for v in d.key) in keys]
    out: dict = {k: 0 for k in ("dashboard_only", "cube_only", "value_differs")}
    for d in mine:
        out[d.kind] = out.get(d.kind, 0) + 1
    students = sorted({d.student for d in mine})
    # trunk-ignore(bandit/B311): seeded sampling for a reproducible check, not security
    out["sample"] = random.Random(seed).sample(students, min(n, len(students)))
    return out


def matching_sample(
    cells: list[Cell], n: int = MATCHING_SAMPLE, seed: int | None = None
) -> list[Cell]:
    """Pick matching cells to drill, to show agreement goes below the totals."""
    matched = [c for c in cells if c.status == "match" and c.in_dashboard]
    # trunk-ignore(bandit/B311): seeded sampling for a reproducible check, not security
    return random.Random(seed).sample(matched, min(n, len(matched)))
