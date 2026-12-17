"""Whether confirmed formulas still hold, and whether Cube serves what its logic gives.

A formula is reconfirmed only when its own inputs changed: the workbook was
published again, or the SQL Cube compiles for a member it uses changed. Cube's
model list returns no member definitions, so each member is fingerprinted by
its compiled SQL. An unrelated Cube change touches nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .compare import Cell, display
from .dashfile import Dashboard, Formula, Sheet


def to_reconfirm(
    d: Dashboard, published: datetime | None, fingerprints: dict[str, str]
) -> list[Formula]:
    """Return the confirmed formulas whose workbook or Cube members changed since.

    Args:
        d: The dashboard file.
        published: The workbook's last-published time; None when Tableau could
            not be read, which leaves only the member check.
        fingerprints: Each member's current fingerprint; a missing or empty one
            counts as changed.
    """
    stale = []
    for sheet in d.sheets:
        for f in sheet.formulas:
            confirmed = datetime.fromisoformat(f.workbook_published)
            changed = any(
                not fingerprints.get(m) or fingerprints.get(m) != fp
                for m, fp in f.member_fingerprints.items()
            )
            if (published is not None and published > confirmed) or changed:
                stale.append(f)
    return stale


@dataclass
class Served:
    """How the default cells Cube serves compare with its logic.

    Attributes:
        sheet: The sheet.
        differing: Cells where the served value differs from the logic value,
            or appears on one side only.
        rollup_refreshed: When Cube's served data was last refreshed, if known.
        lag_explains: Whether the rollup refreshed before the fact table last
            changed, so a gap is refresh lag and noted, not counted.
    """

    sheet: str
    differing: int
    rollup_refreshed: datetime | None
    lag_explains: bool


def served(
    sheet: Sheet,
    logic_cells: list[Cell],
    served_rows: list[dict],
    rollup_refreshed: datetime | None,
    fact_modified: datetime,
) -> Served:
    """Compare Cube's served default cells with the logic check's Cube values."""
    dims = sheet.cube_query.get("dimensions") or []
    measure = sheet.cube_query["measures"][0]
    logic = {tuple(str(v) for v in c.key): c.cube for c in logic_cells if c.in_cube}
    got = {
        tuple(str(r.get(d)).strip() for d in dims): display(r.get(measure), sheet)
        for r in served_rows
    }
    keys = set(logic) | set(got)
    differing = sum(1 for k in keys if logic.get(k) != got.get(k))
    lag = (
        bool(differing)
        and rollup_refreshed is not None
        and rollup_refreshed < fact_modified
    )
    return Served(sheet.name, differing, rollup_refreshed, lag)
