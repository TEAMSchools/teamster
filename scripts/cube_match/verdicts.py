"""A verdict for each sheet a run checked, and for each Cube measure.

A sheet passes when every number it shows matches, or differs only where a
`deliberate` or `dashboard_fix` rule explains it. A difference only a
`cube_fix` or `source_fix` rule explains fails the sheet, because Cube's number
is still wrong until that fix ships. Setup that is not done (a draft or stale
formula, an open owner question, a rule out of its range) blocks it. A measure
takes the worst verdict of the unskipped sheets that show it, and stays
`in_progress` until each of them has a current verdict.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .dashfile import Dashboard, Sheet
from .report import _rows_ok
from .run import RunResult

# Worst first: combining verdicts keeps the first state any of them holds.
STATES = ("fail", "in_progress", "blocked", "pass")

_FIX_KINDS = ("cube_fix", "source_fix")


@dataclass(frozen=True)
class SheetVerdict:
    """One sheet's verdict and the reason codes behind it.

    Attributes:
        sheet: The sheet.
        state: `pass`, `fail` or `blocked`.
        reasons: Every reason code that applied, failing and blocking alike.
    """

    sheet: str
    state: str
    reasons: tuple[str, ...]


def _blocking(d: Dashboard, r: RunResult, sheet: Sheet) -> list[str]:
    hits = r.rule_hits.get(sheet.name, set())
    kinds = {rule.id: rule.kind for rule in d.rules}
    # A range result on fewer than 10 students would narrow a masked count
    # in the committed result file, so it never decides a verdict.
    out_of_range = {
        res.rule for res in r.rules if not res.in_range and res.students >= 10
    }
    found = []
    if any(where == sheet.name for where, _ in r.not_checked):
        found.append("not_checked")
    # Any error while checking formulas leaves to_reconfirm unknown.
    if any(where == "formulas" for where, _ in r.not_checked):
        found.append("formulas_unchecked")
    if any(f in r.to_reconfirm for f in sheet.formulas):
        found.append("formula_stale")
    if any(f.confirmed_on == "draft" for f in sheet.formulas):
        found.append("formula_draft")
    if not sheet.formulas or sheet.name in r.no_formulas:
        found.append("no_formulas")
    if hits & out_of_range:
        found.append("rule_out_of_range")
    if any(kinds.get(h) == "owner_question" for h in hits):
        found.append("owner_question")
    # Steps 5 and 6 drill the students behind cells; a sheet they never
    # reached has unchecked student-level differences.
    if r.steps_reached < 7:
        found.append("run_stopped_early")
    return found


def _failing(d: Dashboard, r: RunResult, sheet: Sheet) -> list[str]:
    name = sheet.name
    kinds = {rule.id: rule.kind for rule in d.rules}
    found = []
    if r.unexplained.get(name, 0):
        found.append("default_cells")
    if any(r.filters.get(name, {}).values()):
        found.append("filter_values")
    if r.combos_differing_by_sheet.get(name, 0):
        found.append("combinations")
    if any(s.sheet == name and s.differing and not s.lag_explains for s in r.served):
        found.append("served")
    if name in r.default and not _rows_ok(name, r.default[name], r):
        found.append("empty_side")
    if r.matching_hidden_by_sheet.get(name, 0):
        found.append("hidden_at_student_level")
    if any(kinds.get(h) in _FIX_KINDS for h in r.rule_hits.get(name, set())):
        found.append("fix_pending")
    return found


def sheet_verdicts(d: Dashboard, r: RunResult) -> dict[str, SheetVerdict]:
    """Return a verdict for each unskipped sheet of the run's dashboard file."""
    out = {}
    for sheet in d.sheets:
        if sheet.skip:
            continue
        failing = _failing(d, r, sheet)
        blocking = _blocking(d, r, sheet)
        state = "fail" if failing else "blocked" if blocking else "pass"
        out[sheet.name] = SheetVerdict(sheet.name, state, tuple(failing + blocking))
    return out


def measures_of(sheet: Sheet) -> list[str]:
    """Return the Cube measures a sheet shows."""
    return list(sheet.cube_query.get("measures") or [])


def combine(states: Iterable[str | None]) -> str:
    """Return the worst state; a missing verdict (None) reads `in_progress`."""
    seen = {s or "in_progress" for s in states}
    return next((s for s in STATES if s in seen), "in_progress")


def measure_states(d: Dashboard, current: dict[str, str]) -> dict[str, str]:
    """Return each measure's state on this dashboard.

    Args:
        d: The dashboard file.
        current: Each sheet's current verdict; a sheet missing from it has
            none yet, which holds its measures at `in_progress`.
    """
    by_measure: dict[str, list[str | None]] = {}
    for sheet in d.sheets:
        if sheet.skip:
            continue
        for m in measures_of(sheet):
            by_measure.setdefault(m, []).append(current.get(sheet.name))
    return {m: combine(states) for m, states in sorted(by_measure.items())}
