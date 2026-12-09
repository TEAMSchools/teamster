"""Say, per Cube member, whether the validator showed Cube matches the dashboard.

Read from the view's latest run and its sort under the file's current
decisions, and written to `verdicts/<key>.json` beside the validation file,
committed with it for `scripts/asana_sync.py`, which reads them from
`origin/main`. A comparison passes when nothing differs or every difference is
decided with a call that leaves Cube correct (`PASSING_CALLS`); any other
call, or a difference no decision settles, fails it. A comparison not
compared (unconfirmed, skipped, stale, or changed since its result:
`sort.comparisons_waiting`) says nothing. A failure lands on the comparison's
measure, not on the dims it cuts by (`member_verdicts`).

The file holds no row values and no decision's own words: only member names,
comparison ids, calls and this module's fixed reasons.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from . import checkpoints, coverage, pipeline, results, sort
from .config import Comparison, ViewConfig
from .formula import NO_ROWS
from .moment import Build
from .report import RunResult, run_stamp

# Beside the validation file: `<its folder>/verdicts/<key>.json`.
FOLDER = "verdicts"
# The line width the commit hook's prettier wraps JSON at (`dumps`).
WIDTH = 80
UNTIL_SORT = "the Asana sync counts {what} as failing until `sort` runs"
# The calls that leave Cube correct: the difference is intended, or the
# dashboard is the side to fix.
PASSING_CALLS = ("deliberate", "fix_dashboard")


def call_failure(call: str) -> str:
    """Why a difference decided with `call` fails its comparison; empty when
    the call leaves Cube correct."""
    if call in PASSING_CALLS:
        return ""
    return f"decided {call}" if call else "no decision"


def comparison_roles(view: str, comparison: Comparison) -> dict[str, str]:
    """The members a comparison checks, each `measure` or `dimension`.

    Its measure is the one measure. Its dims, the filters it applies (a
    default or a cut sets them), and the columns its row SQL selects
    (`pipeline.row_pairs`) are dimensions. A filter no default or cut sets,
    and a scope member, check nothing.
    """
    applied = dict.fromkeys(
        caption
        for cut in pipeline.comparison_cuts(comparison)
        for caption in {**comparison.defaults, **cut}
        if caption in comparison.filters
    )
    roles = {pipeline.member_name(view, comparison.measure): "measure"}
    for name in [
        *(d.cube for d in comparison.dims),
        *(comparison.filters[c].cube for c in applied),
        *(p.cube for p in pipeline.row_pairs(comparison)),
    ]:
        roles.setdefault(pipeline.member_name(view, name), "dimension")
    return roles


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
    """Each member a compared comparison speaks for, and its verdict.

    A comparison's outcome lands on its measure: a measure fails when any
    comparison it is the measure of fails, and passes when all of them pass.
    A dimension passes when a comparison covering it passes, and has no
    verdict when only failing ones cover it: a measure's failure never fails
    the dims it is cut by. A member that is one comparison's measure and
    another's dimension takes its measure role's failure, else passes when
    either role passes.

    Returns:
        `{member: {verdict, role, comparisons, why}}` in member order. A fail
        names the failing comparisons and `<id>: <why>` for each; a pass names
        the passing comparisons covering it and an empty `why`. `role` is
        `measure` when the member is any compared comparison's measure. A
        member with no verdict is left out.
    """
    measure_of: dict[str, list[str]] = {}
    covered_by: dict[str, list[str]] = {}
    for c in cfg.comparisons:
        if c.id not in outcome:
            continue
        for member, role in comparison_roles(cfg.view, c).items():
            covered_by.setdefault(member, []).append(c.id)
            if role == "measure":
                measure_of.setdefault(member, []).append(c.id)
    out: dict[str, dict] = {}
    for member in sorted(covered_by):
        role = "measure" if member in measure_of else "dimension"
        failed = [
            cid for cid in measure_of.get(member, []) if outcome[cid][0] == "fail"
        ]
        passed = [cid for cid in covered_by[member] if outcome[cid][0] == "pass"]
        if failed:
            verdict, ids = "fail", failed
            why = "; ".join(f"{cid}: {outcome[cid][1]}" for cid in failed)
        elif passed:
            verdict, ids, why = "pass", passed, ""
        else:
            continue
        out[member] = {"verdict": verdict, "role": role, "comparisons": ids, "why": why}
    return out


def build(cfg: ViewConfig, run: RunResult, loaded: dict) -> dict:
    """The verdicts file's contents; `moment` names the sorted run's folder.

    No write time: a rewrite with the same verdicts changes nothing to commit.
    """
    return {
        "key": cfg.key,
        "view": cfg.view,
        "asana_dashboard": cfg.asana_dashboard,
        "moment": run_stamp(run.moment),
        "stale": False,
        "members": member_verdicts(cfg, outcomes(cfg, run, loaded)),
    }


def _lines(value: Any, indent: int, head: str, tail: str) -> list[str]:
    pad = " " * indent
    if isinstance(value, dict) and value:
        items = list(value.items())
        lines = [f"{pad}{head}{{"]
        for n, (k, v) in enumerate(items):
            more = "," if n < len(items) - 1 else ""
            lines += _lines(v, indent + 2, f"{json.dumps(k)}: ", more)
        return [*lines, f"{pad}}}{tail}"]
    if isinstance(value, list) and value:
        flat = f"{pad}{head}{json.dumps(value)}{tail}"
        if len(flat) <= WIDTH and not any(isinstance(v, (dict, list)) for v in value):
            return [flat]
        lines = [f"{pad}{head}["]
        for n, v in enumerate(value):
            lines += _lines(v, indent + 2, "", "," if n < len(value) - 1 else "")
        return [*lines, f"{pad}]{tail}"]
    return [f"{pad}{head}{json.dumps(value)}{tail}"]


def dumps(data: dict) -> str:
    """`data` as the commit hook's prettier prints JSON: 2-space indent, and a
    list of plain values on one line when it fits in `WIDTH`. A file written
    this way is no diff after the hook formats it."""
    return "\n".join(_lines(data, 0, "", "")) + "\n"


def from_production(cfg: ViewConfig, own: ViewConfig) -> bool:
    """Whether a run of `cfg` reads the facts the validation file `own` names.

    A `--fact-dataset` run of a dev build reads a model not in production, so
    its verdicts would tag rows for a Cube that has not shipped: the committed
    file is neither written nor marked stale from it (`say_not_production`).
    `--fact-dataset` naming the file's own dataset is a production run.
    """
    return (cfg.fact, cfg.also_facts) == (own.fact, own.also_facts)


def say_not_production(cfg: ViewConfig) -> None:
    print(
        f"{cfg.key}: verdicts left as they are: they are written only from "
        f"production runs, and this one read {cfg.fact}",
        file=sys.stderr,
    )


def path(cfg: ViewConfig, base: Path) -> Path:
    """Where the verdicts of the validation file in `base` are committed."""
    return base / FOLDER / f"{cfg.key}.json"


def mark_stale(cfg: ViewConfig, base: Path, moment: Build | None = None) -> Path | None:
    """Mark the file's verdicts stale, keeping its members, so the Asana sync
    counts each one as failing until `sort` writes them again.

    Args:
        cfg: The validation file.
        base: The validation file's directory.
        moment: The run its verdicts no longer speak for, recorded as the
            file's `moment`; None keeps the moment it has.

    Returns:
        The path marked, or None when it has no verdicts file or one that
        cannot be read, which is left as it is.
    """
    target = path(cfg, base)
    try:
        data = json.loads(target.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    data["stale"] = True
    if moment is not None:
        data["moment"] = run_stamp(moment)
    checkpoints.write_text(target, dumps(data))
    return target


def mark_compared(cfg: ViewConfig, base: Path, moment: Build) -> Path | None:
    """After `compare` saved a run: mark the verdicts stale and say so."""
    marked = mark_stale(cfg, base, moment)
    if marked is not None:
        print(
            f"{cfg.key}: verdicts marked stale ({marked}); "
            + UNTIL_SORT.format(what="them"),
            file=sys.stderr,
        )
    return marked


def write(cfg: ViewConfig, cache_root: Path, base: Path) -> Path | None:
    """Rewrite the file's verdicts from its latest run and sort.

    Args:
        cfg: The validation file.
        cache_root: The local cache, which holds the runs and sorts.
        base: The validation file's directory: stored explanation paths are
            relative to it, and the verdicts are written beside it (`path`).

    Returns:
        The path written, or None when the run has no usable sort
        (`sort.checked_sort` refuses): the old file is marked stale
        (`mark_stale`), since the change that asked for the write may change
        its verdicts, and stderr says why.
    """
    try:
        run, run_json = results.latest_run(cfg, cache_root)
        loaded = sort.checked_sort(run, run_json, cfg.decisions, base)
    except pipeline.Refusal as exc:
        marked = mark_stale(cfg, base)
        what = f"{marked}, marked stale," if marked else "the file"
        print(
            f"{cfg.key}: verdicts not written: {exc}; " + UNTIL_SORT.format(what=what),
            file=sys.stderr,
        )
        return None
    target = path(cfg, base)
    checkpoints.write_text(target, dumps(build(cfg, run, loaded)))
    return target
