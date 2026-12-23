"""Setup: check each sheet's SQL against what Tableau publishes.

One copy of the workbook, with the sheets unhidden, goes to `TEMP-CB`. Each
sheet is exported in its default state and with a few non-default filter
values, and its SQL must reproduce every export at the sheet's decimals. That
catches Tableau calculations that ignore a filter on purpose (FIXED
level-of-detail), which a plain WHERE clause would get wrong. A mismatch here
is a mapping problem in the sheet's SQL, not a Cube finding.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from .compare import (
    dash_where,
    display,
    effective_exclusions,
    effective_values,
    fill,
)
from .dashfile import Dashboard, Sheet


@dataclass
class SheetSetup:
    """How one sheet's SQL compared with its exports.

    Attributes:
        sheet: The sheet.
        exports: Exports compared.
        matched: Whether every export was reproduced.
        mismatches: Each export that was not, in plain words.
    """

    sheet: str
    exports: int = 0
    matched: bool = False
    mismatches: list[str] = field(default_factory=list)


def parse_number(text: str | None) -> float | None:
    """Read an exported number, ignoring `%` signs and thousands commas."""
    if text is None or not str(text).strip():
        return None
    return float(str(text).replace("%", "").replace(",", "").strip())


def _round(value: float | None, decimals: int) -> float | None:
    if value is None:
        return None
    quantum = Decimal(1).scaleb(-decimals)
    return float(Decimal(str(value)).quantize(quantum, rounding=ROUND_HALF_UP))


def _text(value) -> str:
    """A key as text; 0 stays "0", only a missing value is blank."""
    return "" if value is None else str(value).strip()


def _from_export(sheet: Sheet, rows: list[dict]) -> dict[tuple, float | None]:
    names = sheet.export_names
    out = {}
    for r in rows:
        if any(_text(r.get(c)) != v for c, v in sheet.export_rows.items()):
            continue
        # A grand or sub total row reads "All" in its key columns, or "*" where
        # the column is an attribute that spans several values in the total.
        if any(_text(r.get(names.get(k, k))) in ("All", "*") for k in sheet.keys):
            continue
        key = tuple(
            sheet.export_aliases.get(k, {}).get(shown, shown)
            for k in sheet.keys
            for shown in [_text(r.get(names.get(k, k)))]
        )
        if sheet.export_count:
            # A roster shows no number: its value is how many rows share the key.
            out[key] = (out.get(key) or 0) + 1.0
            continue
        text = r.get(names.get("value", "value"))
        value = parse_number(text)
        if value is not None and sheet.percent and "%" not in str(text):
            value *= 100
        out[key] = _round(value, sheet.decimals)
    return out


def _from_sql(sheet: Sheet, rows: list[dict]) -> dict[tuple, float | None]:
    return {
        tuple(_text(r.get(k)) for k in sheet.keys): display(r.get("value"), sheet)
        for r in rows
    }


def _candidates(sheet: Sheet, wh, rng: random.Random, extra: int) -> list[dict]:
    pairs = []
    for f in sheet.filters:
        if not (f.member and f.column) or f.exclude:
            # A view filter on an "everything except" filter sets what it
            # leaves out, so one value cannot be exported through it.
            continue
        # trunk-ignore(bandit/B608): SQL built from the dashboard file the analyst writes, run read-only
        sql = f"SELECT DISTINCT {f.column} AS v FROM ({fill(sheet, group_by=[f])}) LIMIT 50"
        for row in wh.run(sql).rows:
            value = row["v"]
            if isinstance(value, bool):
                value = "true" if value else "false"
            if value is not None and (not f.values or value not in f.values):
                pairs.append({f.caption: str(value)})
    rng.shuffle(pairs)
    return pairs[:extra]


def setup(
    d: Dashboard, tbl, wh, extra: int = 3, seed: int | None = None
) -> list[SheetSetup]:
    """Publish one copy, export each sheet, and check each sheet's SQL reproduces it."""
    live = [s for s in d.sheets if not s.skip]
    worksheets = list(dict.fromkeys(s.worksheet or s.name for s in live))
    try:
        copy = tbl.publish_copy(d.workbook, worksheets)
    except Exception as exc:  # noqa: BLE001 - setup reports, never stops
        why = f"not set up: the TEMP-CB copy could not be published ({exc})"
        return [SheetSetup(s.name, mismatches=[why]) for s in live]
    # trunk-ignore(bandit/B311): seeded sampling for a reproducible check, not security
    rng = random.Random(seed)
    out = []
    for sheet in live:
        result = SheetSetup(sheet.name)
        try:
            for filters in [{}, *_candidates(sheet, wh, rng, extra)]:
                sent = {**sheet.parameters, **filters}
                exported = _from_export(
                    sheet, tbl.export(copy, sheet.worksheet or sheet.name, sent)
                )
                chosen = {k: [v] for k, v in filters.items()}
                where = dash_where(
                    sheet,
                    effective_values(sheet, chosen),
                    effective_exclusions(sheet, chosen),
                )
                computed = _from_sql(sheet, wh.run(fill(sheet, where)).rows)
                result.exports += 1
                if not filters and not exported:
                    # Nothing to compare: an empty sheet would "reproduce" anything.
                    result.mismatches.append(
                        "default: the export is empty, so nothing was compared"
                    )
                differing = sum(
                    1
                    for k in set(exported) | set(computed)
                    if exported.get(k) != computed.get(k)
                )
                if differing:
                    label = (
                        ", ".join(f"{k}={v}" for k, v in filters.items()) or "default"
                    )
                    result.mismatches.append(f"{label}: {differing} cells differ")
            result.matched = not result.mismatches
        except Exception as exc:  # noqa: BLE001 - one sheet never stops the rest
            result.matched = False
            result.mismatches = [f"not set up: {exc}"]
        out.append(result)
    return out
