"""Say, per Cube member, whether the validator showed Cube matches the dashboard.

Read from the view's latest run and its sort under the file's current
decisions, and written to `verdicts.json` in the file's cache folder, beside
its runs, for `scripts/asana_sync.py`. A comparison passes when nothing
differs or every difference is decided with a call that leaves Cube correct
(`PASSING_CALLS`); any other call, or a difference no decision settles,
fails it. A comparison not compared (unconfirmed, skipped, stale, or changed
since its result: `sort.comparisons_waiting`) says nothing. A member passes
when a comparison covers it and every comparison covering it passes.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import checkpoints, coverage, pipeline, results, sort
from .config import Comparison, ViewConfig
from .formula import NO_ROWS
from .report import RunResult, run_stamp

FILE = "verdicts.json"
# The calls that leave Cube correct: the difference is intended, or the
# dashboard is the side to fix.
PASSING_CALLS = ("deliberate", "fix_dashboard")


def call_failure(call: str) -> str:
    """Why a difference decided with `call` fails its comparison; empty when
    the call leaves Cube correct."""
    if call in PASSING_CALLS:
        return ""
    return f"decided {call}" if call else "no decision"


def comparison_members(view: str, comparison: Comparison) -> list[str]:
    """The members a comparison checks: its measure, its dims, and the columns
    its row SQL selects (`pipeline.row_pairs`). Scope and filter members only
    narrow the rows; no value of theirs is compared."""
    return pipeline.unique(
        pipeline.member_name(view, name)
        for name in [
            comparison.measure,
            *(d.cube for d in comparison.dims),
            *(p.cube for p in pipeline.row_pairs(comparison)),
        ]
    )


def _cells_held(cfg: ViewConfig, run: RunResult, comparison_id: str) -> bool:
    """Every `cells` cell of the comparison holds a row group, so its groups,
    each settled on its own, settle it (`coverage.placed`)."""
    comparison = next((c for c in cfg.comparisons if c.id == comparison_id), None)
    if comparison is None:
        return False
    pool = [*run.applied.open, *(g for _, g in run.applied.quiet)]
    cells = [
        cell
        for cell in run.diff_cells
        if cell.get("comparison") == comparison_id and cell.get("kind") != "formula"
    ]
    return bool(cells) and all(
        coverage.placed(cell, pool, comparison) for cell in cells
    )


def outcomes(
    cfg: ViewConfig, run: RunResult, loaded: dict
) -> dict[str, tuple[str, str]]:
    """Each compared comparison's outcome, `pass` or `fail`, and why it fails.

    Args:
        cfg: The validation file.
        run: The view's latest run, with the file's decisions applied.
        loaded: Its sort, its items marked by the cause decisions that decide
            them (`sort.checked_sort`).

    Returns:
        `{comparison id: (verdict, why)}` for each confirmed comparison not
        waiting (`sort.comparisons_waiting`), in file order; `why` is empty
        for a pass. A row group closed by a decision, or explained and decided
        by cause decisions, takes their calls; a formula difference or a
        missing cut or filter takes its decision's call. A cell set is settled
        by its groups when the sort marks it decided or each of its cells
        holds a group, unless the formula check left some of the
        comparison's cells to coverage (`sort.formulas_not_compared`) for a
        reason other than `formula.NO_ROWS`; else it fails, as does anything
        open.
    """
    waiting = sort.comparisons_waiting(cfg, run, loaded)
    found: dict[str, list[str]] = {
        c.id: [] for c in cfg.comparisons if c.confirmed and c.id not in waiting
    }
    calls = {d.id: d.call for d in cfg.decisions}
    items = {i.get("key", ""): i for i in loaded.get("items", [])}
    unchecked = sort.formulas_not_compared(loaded)

    def fail(comparison_id: str, why: str) -> None:
        if why and comparison_id in found:
            found[comparison_id].append(why)

    applied = run.applied
    for d, g in applied.quiet:
        fail(g.comparison_id, call_failure(d.call))
    for d, diff in applied.quiet_cells:
        fail(diff.comparison_id, call_failure(d.call))
    for d, gap in applied.quiet_gaps:
        for cid in gap.comparisons:
            fail(cid, call_failure(d.call))
    for gap in applied.open_gaps:
        for cid in gap.comparisons:
            fail(cid, f"missing {gap.kind} not decided")
    for g in applied.open:
        item = items.get(sort.open_key(g)) or {}
        if item.get("decided") is not True:
            fail(g.comparison_id, "row group not decided")
            continue
        for decision_id in (item.get("decisions") or {}).values():
            fail(g.comparison_id, call_failure(calls.get(decision_id or "", "")))
    for diff in applied.open_cells:
        cid = diff.comparison_id
        if diff.kind == "formula":
            fail(cid, "formula difference not decided")
            continue
        # A cell the formula check could not compare may still differ on its
        # matched rows, which no decision on its groups speaks to. A cell with
        # no rows both sides hold (`NO_ROWS`) has none: its unmatched rows,
        # which its groups cover, are all of its difference.
        if set(unchecked.get(cid, {})) - {NO_ROWS}:
            fail(cid, "cells the formula check left to coverage")
            continue
        item = items.get(sort.open_key(diff)) or {}
        if item.get("decided") is not True and not _cells_held(cfg, run, cid):
            fail(cid, "differing cells no row group holds")
    return {
        cid: ("fail", ", ".join(dict.fromkeys(whys))) if whys else ("pass", "")
        for cid, whys in found.items()
    }


def member_verdicts(
    cfg: ViewConfig, outcome: dict[str, tuple[str, str]]
) -> dict[str, dict]:
    """Each member some compared comparison covers, and its verdict.

    Returns:
        `{member: {verdict, comparisons, why}}`: `pass` with every covering
        comparison when all of them pass, else `fail` with the failing ones
        and `<id>: <why>` for each. A member no comparison with an outcome
        covers is left out.
    """
    covering: dict[str, list[str]] = {}
    for c in cfg.comparisons:
        if c.id in outcome:
            for member in comparison_members(cfg.view, c):
                covering.setdefault(member, []).append(c.id)
    out: dict[str, dict] = {}
    for member, ids in covering.items():
        failed = [cid for cid in ids if outcome[cid][0] == "fail"]
        if failed:
            out[member] = {
                "verdict": "fail",
                "comparisons": failed,
                "why": "; ".join(f"{cid}: {outcome[cid][1]}" for cid in failed),
            }
        else:
            out[member] = {"verdict": "pass", "comparisons": ids}
    return out


def build(cfg: ViewConfig, run: RunResult, loaded: dict, now: datetime) -> dict:
    """The verdicts file's contents; `moment` names the sorted run's folder."""
    return {
        "key": cfg.key,
        "view": cfg.view,
        "asana_dashboard": cfg.asana_dashboard,
        "moment": run_stamp(run.moment),
        "written_at": now.astimezone(timezone.utc).isoformat(),
        "members": member_verdicts(cfg, outcomes(cfg, run, loaded)),
    }


def write(cfg: ViewConfig, cache_root: Path, base: Path, now: datetime) -> Path | None:
    """Rewrite the file's `verdicts.json` from its latest run and sort.

    Args:
        cfg: The validation file.
        cache_root: The local cache.
        base: The validation file's directory, which stored explanation paths
            are relative to.
        now: When it is written.

    Returns:
        The path written, or None when the run has no usable sort
        (`sort.checked_sort` refuses): the old file is left as it was and
        stderr says why.
    """
    try:
        run, run_json = results.latest_run(cfg, cache_root)
        loaded = sort.checked_sort(run, run_json, cfg.decisions, base)
    except pipeline.Refusal as exc:
        print(f"{cfg.key}: verdicts not written: {exc}", file=sys.stderr)
        return None
    path = cache_root / cfg.key / FILE
    checkpoints.write_text(path, json.dumps(build(cfg, run, loaded, now), indent=1))
    return path
