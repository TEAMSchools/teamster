"""Whether confirmed formulas still hold, and whether Cube serves what its logic gives.

A formula is reconfirmed only when its own inputs changed: the sheet's own
calculations changed (or, with no recorded sheet fingerprint, the workbook was
published again), or the SQL Cube compiles for a member it uses changed. Cube's
model list returns no member definitions, so each member is fingerprinted by
its compiled SQL. An unrelated Cube change touches nothing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from .compare import Cell, display
from .dashfile import Dashboard, Formula, Sheet


def to_reconfirm(
    d: Dashboard,
    published: datetime | None,
    fingerprints: dict[str, str],
    sheet_fingerprints: dict[str, str] | None = None,
) -> list[Formula]:
    """Return the confirmed formulas whose workbook or Cube members changed since.

    Args:
        d: The dashboard file.
        published: The workbook's last-published time; None when Tableau could
            not be read, which leaves only the member check.
        fingerprints: Each member's current fingerprint; a missing or empty one
            counts as changed.
        sheet_fingerprints: Each worksheet's current calculation fingerprint;
            where a formula recorded one, it decides instead of the publish date.
    """
    stale = []
    for sheet in d.sheets:
        for f in sheet.formulas:
            confirmed = datetime.fromisoformat(f.workbook_published)
            current = (sheet_fingerprints or {}).get(sheet.worksheet or sheet.name)
            if f.workbook_fingerprint and current:
                workbook_changed = current != f.workbook_fingerprint
            else:
                workbook_changed = published is not None and published > confirmed
            changed = any(
                not fingerprints.get(m) or fingerprints.get(m) != fp
                for m, fp in f.member_fingerprints.items()
            )
            if workbook_changed or changed:
                stale.append(f)
    return stale


_MIDNIGHT = re.compile(r"^(\d{4}-\d{2}-\d{2})T00:00:00(?:\.0+)?Z?$")


def norm_key(value) -> str:
    """Write a served key the way BigQuery casts it to text in the comparison."""
    if isinstance(value, bool):
        return "true" if value else "false"
    text = str(value).strip()
    if text in ("True", "False"):
        return text.lower()
    m = _MIDNIGHT.match(text)
    return m.group(1) if m else text


@dataclass
class Served:
    """How the default cells Cube serves compare with its logic.

    Attributes:
        sheet: The sheet.
        differing: Cells where the served value differs from the logic value,
            or appears on one side only.
        rollup_refreshed: When the rollup Cube answered from was built; None when
            it answered from the warehouse.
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
    fact_modified: datetime | None,
) -> Served:
    """Compare Cube's served default cells with the logic check's Cube values."""
    dims = sheet.cube_query.get("dimensions") or []
    measure = sheet.cube_query["measures"][0]
    logic = {tuple(str(v) for v in c.key): c.cube for c in logic_cells if c.in_cube}
    got = {
        tuple(norm_key(r.get(d)) for d in dims): display(r.get(measure), sheet)
        for r in served_rows
    }
    keys = set(logic) | set(got)
    differing = sum(1 for k in keys if logic.get(k) != got.get(k))
    # Lag explains a gap only when Cube answered from a rollup built before the
    # fact table last changed; with either time unknown, the gap counts.
    lag = (
        bool(differing)
        and rollup_refreshed is not None
        and fact_modified is not None
        and rollup_refreshed < fact_modified
    )
    return Served(sheet.name, differing, rollup_refreshed, lag)
