"""Whether confirmed formulas still hold, and whether Cube serves what its logic gives.

A formula is reconfirmed only when its own inputs changed: the workbook was
published again, or the text of a Cube member it uses changed. An unrelated
Cube change touches nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from .compare import Cell
from .dashfile import Dashboard, Formula, Sheet


def to_reconfirm(
    d: Dashboard, published: datetime, members: dict[str, dict]
) -> list[Formula]:
    """Return the confirmed formulas whose workbook or Cube members changed since."""
    stale = []
    for sheet in d.sheets:
        for f in sheet.formulas:
            confirmed = datetime.fromisoformat(f.workbook_published)
            changed = any(
                members.get(m, {}).get("sql_text") != text
                for m, text in f.member_text.items()
            )
            if published > confirmed or changed:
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


def _display(value, sheet: Sheet) -> float | None:
    """Round like BigQuery's ROUND (half away from zero) on the display scale."""
    if value is None:
        return None
    scaled = Decimal(str(value)) * (100 if sheet.percent else 1)
    quantum = Decimal(1).scaleb(-sheet.decimals)
    return float(scaled.quantize(quantum, rounding=ROUND_HALF_UP))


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
        tuple(str(r.get(d)).strip() for d in dims): _display(r.get(measure), sheet)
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
