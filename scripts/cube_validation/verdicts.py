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

import dataclasses
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import (
    checkpoints,
    coverage,
    latest,
    local_main,
    pipeline,
    results,
    sheet_coverage,
    sort,
)
from .config import DEFAULT_FACT_DATASET, Comparison, ViewConfig
from .formula import NO_ROWS
from .moment import Build
from .reconcile import FORMULA_CHECK
from .report import RunResult, run_stamp

# Beside the validation file: `<its folder>/verdicts/<key>.json`.
FOLDER = "verdicts"
# The line width the commit hook's prettier wraps JSON at (`dumps`).
WIDTH = 80
UNTIL_SORT = "the Asana sync counts {what} as failing until `sort` runs"
# Production Cube Cloud's REST host. Verdicts are written from runs against
# it, or from a local server of `main`'s Cube source while that source is
# still `main`'s (`not_production`): any other local Cube serves a model not
# merged. `scripts/asana_sync.py` keeps its own copy, a test holds the two
# equal.
PRODUCTION_CUBE_HOST = "safe-hollsopple.gcp-us-central1.cubecloudapp.dev"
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

    Its measure and its row values (`rows.values`), whose differences its
    outcome speaks to, are measures. Its dims, the filters it applies (a
    default or a cut sets them), and the other columns its row SQL selects
    (`pipeline.row_pairs`) are dimensions. A filter no default or cut sets,
    and a scope member, check nothing.
    """
    applied = dict.fromkeys(
        caption
        for cut in pipeline.comparison_cuts(comparison)
        for caption in {**comparison.defaults, **cut}
        if caption in comparison.filters
    )
    values = comparison.rows.values if comparison.rows else []
    roles = {
        pipeline.member_name(view, name): "measure"
        for name in [comparison.measure, *(p.cube for p in values)]
    }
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


def build(
    cfg: ViewConfig, run: RunResult, loaded: dict, *, sheets: dict | None = None
) -> dict:
    """The verdicts file's contents; `moment` names the sorted run's folder.

    `sheets` is the sheet coverage (`sheet_coverage.sheets_verdict`); None
    when the sheets were not checked.

    No write time: a rewrite with the same verdicts changes nothing to commit.
    """
    return {
        "key": cfg.key,
        "view": cfg.view,
        "asana_dashboard": cfg.asana_dashboard,
        "moment": run_stamp(run.moment),
        "stale": False,
        "members": member_verdicts(cfg, outcomes(cfg, run, loaded)),
        "sheets": sheets,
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
    """Whether a run of `cfg` reads the production facts the validation file
    `own` names.

    A `--fact-dataset` run of a dev build, or a file whose own facts are a dev
    build's, reads a model not in production, so its verdicts would tag rows
    for a Cube that has not shipped: the committed file is neither written nor
    marked stale from it. `--fact-dataset` naming the file's own dataset is a
    production run.
    """
    facts = [own.fact, *own.also_facts]
    return (cfg.fact, cfg.also_facts) == (own.fact, own.also_facts) and all(
        f.split(".", 1)[0] == DEFAULT_FACT_DATASET for f in facts
    )


def main_tree_of(base: Path, known: dict[Path, str] | None = None) -> Callable[[], str]:
    """Reads the fingerprint of `origin/main`'s served `src/cube`
    (`local_main.main_tree`), fetched, from the repository holding the
    validation file in `base`. Nothing runs until it is called, so a run
    against production Cube never calls git.

    `known` is one command's memo, by repository: main's fingerprint is
    fetched at most once per command, and a `--local-main` session puts in
    the one it just fetched (`cli._cube_session`). It is never shared between
    commands, since `main` moves. Without one, each callable fetches once.
    """
    memo: dict[Path, str] = {} if known is None else known

    def read() -> str:
        repo = local_main.repo_root(base)
        if repo not in memo:
            memo[repo] = local_main.main_tree(repo)
        return memo[repo]

    return read


def not_production(
    run: RunResult, own: ViewConfig, *, main_tree: Callable[[], str] | None = None
) -> str:
    """Why `run`'s verdicts may not be committed for the validation file `own`;
    empty when they may.

    Verdicts vouch only for a model on `main`. A run against production Cube
    (`PRODUCTION_CUBE_HOST`) checked one. A run against a local server of
    `main`'s Cube source recorded the source's tree (`cube_source`), and still
    checks one while that tree is `main`'s `src/cube` (`main_tree`, called only
    for such a run); a later commit to `main` that left `src/cube` alone
    changes nothing. A run against any other Cube checked a model that may not
    be merged. A run of facts other than `own`'s production ones
    (`from_production`), or one saved before runs recorded their
    `also_facts`, may have read a dev build.
    """
    if run.cube_host != PRODUCTION_CUBE_HOST:
        if not (run.cube_source and main_tree):
            why = (
                "they are written only from runs against production Cube, and "
                f"this one ran against {run.cube_host or 'an unrecorded Cube'}"
            )
            if not run.cube_source:
                why += (
                    "; run compare with --local-main to write verdicts without "
                    "Cube Cloud"
                )
            return why
        try:
            tree = main_tree()
        except pipeline.Refusal as exc:
            return f"main's src/cube could not be read: {exc}"
        if tree != run.cube_source["tree"]:
            return (
                "main's src/cube changed since this run; compare again with "
                "--local-main"
            )
    read = dataclasses.replace(
        own, fact=run.fact, also_facts=list(run.also_facts or [])
    )
    if run.also_facts is None or not from_production(read, own):
        return (
            f"they are written only from production runs, and this one read {run.fact}"
        )
    return ""


def say_not_production(cfg: ViewConfig, why: str) -> None:
    print(f"{cfg.key}: verdicts left as they are: {why}", file=sys.stderr)


def say_dev_build(cfg: ViewConfig) -> None:
    say_not_production(
        cfg,
        f"they are written only from production runs, and this one read {cfg.fact}",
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
    except OSError, ValueError:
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


SORT_ELSEWHERE = (
    "this sort queried a Cube other than the local one of main's src/cube the "
    "run was checked against; rerun sort with --local-main"
)


# Why a recorded Cube may not vouch for a run's verdicts now (`vouches_now`).
ELSEWHERE = "elsewhere"  # not the tree of the run against main's Cube source
NOT_PRODUCTION = "not production"  # a deployed Cube other than production
MAIN_MOVED = "main moved"  # a local Cube of a src/cube main no longer has


def vouches_now(run: RunResult, on: dict, *, main_tree: Callable[[], str]) -> str:
    """Empty when work done on the recorded Cube `on` (`{cube_host, tree}`)
    may vouch for `run`'s verdicts now, a run `not_production` passed; else
    why not: `ELSEWHERE`, `NOT_PRODUCTION`, `MAIN_MOVED`, or why main's tree
    could not be read.

    A run against `main`'s Cube source needs work on that same tree. A run
    against production Cube needs work on production, or on a local server
    of `main`'s current `src/cube` (`main_tree`, called only then). The one
    reading of "may vouch" for a verdict write: `may_vouch` is the looser
    one for what a sort keeps and a compose files, which has no main tree at
    hand, so it takes any tree for a run against production Cube.
    """
    if run.cube_source:
        return "" if on.get("tree") == run.cube_source["tree"] else ELSEWHERE
    if on.get("cube_host") == PRODUCTION_CUBE_HOST:
        return ""
    if not on.get("tree"):
        return NOT_PRODUCTION
    try:
        tree = main_tree()
    except pipeline.Refusal as exc:
        return f"main's src/cube could not be read: {exc}"
    return "" if tree == on["tree"] else MAIN_MOVED


def sorted_elsewhere(
    run: RunResult, loaded: dict, *, main_tree: Callable[[], str]
) -> str:
    """Why the sort `loaded` may not vouch for `run`, a run `not_production`
    passed; empty when it may.

    A sort's explanations, value checks and formula check query its own Cube,
    and the formula check recomposes `run.json` through it, so a sort must
    query a model the run's verdicts may vouch for (`vouches_now`;
    `sort.sort_run` records it as `sorted_on`). A sort that recorded no Cube
    came from an older validator: production's sorts then were production's,
    a local run's cannot be told apart.
    """
    on = loaded.get("sorted_on")
    on = on if isinstance(on, dict) else None
    if on is None:
        if run.cube_source:
            return "the sort records no Cube it queried; sort again with --local-main"
        return ""
    host = on.get("cube_host") or "an unrecorded Cube"
    why = vouches_now(run, on, main_tree=main_tree)
    if why == ELSEWHERE:
        return SORT_ELSEWHERE
    if why == NOT_PRODUCTION:
        return (
            f"this sort queried {host}, not production Cube; sort again against "
            "production Cube or with --local-main"
        )
    if why == MAIN_MOVED:
        return (
            f"this sort queried {host}, a local Cube of a src/cube main no "
            "longer has; sort again against production Cube or with --local-main"
        )
    return why


FORMULA_MAIN_MOVED = (
    "a formula check was computed on Cube code main no longer has; sort again "
    "against production Cube or with --local-main"
)


def formula_checked_elsewhere(
    cfg: ViewConfig,
    run: RunResult,
    run_json: Path,
    cache_root: Path,
    *,
    main_tree: Callable[[], str],
) -> str:
    """Why a cell `run.json` files on a formula check's word may not stand in
    `run`'s verdicts; empty when every one may.

    A compose files a kept check by `may_vouch`, which takes any tree for a
    run against production Cube; a check run on a tree main has since left
    stays filed until a sort drops it (`stands_for_sort`) and runs it again.
    So each comparison whose cells are filed so must keep a check of its
    latest result (`sort.stored_check`) whose `computed_on` vouches now
    (`vouches_now`); one that records no Cube, or no such check, does not.
    Each reason names the command that clears it: with no such check because
    a `compare` stopped before composing the run from its new result
    (`results.composed_from`), that is `compare`, since a sort cannot compose
    such a run.
    """
    cids = sorted(
        {
            c["comparison"]
            for c in run.diff_cells
            if c.get("kind") == "formula" and c.get("origin") == FORMULA_CHECK
        }
    )
    if not cids:
        return ""
    held = latest.read_all(latest.folder(cache_root / cfg.key, cfg.fact), cfg.fact)
    for cid in cids:
        if cid not in held or sort.stored_check(held[cid]) is None:
            confirmed = [c for c in cfg.comparisons if c.confirmed]
            if not results.composed_from(
                json.loads(run_json.read_text()), confirmed, held
            ):
                return (
                    f"the run files {cid}'s cells from a formula check, but is "
                    "not composed from the latest results; compare again to "
                    "finish the run, then sort"
                )
            return (
                f"no formula check of {cid}'s latest result is kept, yet the run "
                "files its cells; sort again"
            )
        on = held[cid].data["formula_check"].get("computed_on")
        if not isinstance(on, dict):
            return f"the formula check of {cid} records no Cube it ran on; sort again"
        why = vouches_now(run, on, main_tree=main_tree)
        if why == MAIN_MOVED:
            return FORMULA_MAIN_MOVED
        if why:
            host = on.get("cube_host") or "an unrecorded Cube"
            return (
                f"the formula check of {cid} was computed on {host}, which may "
                "not vouch for this run; sort again"
            )
    return ""


def may_vouch(
    on: dict | None,
    *,
    fact: str,
    also_facts: list[str] | None,
    cube_host: str,
    cube_source: dict | None,
) -> bool:
    """Whether work done on the Cube `on` (`{cube_host, tree}`, as
    `sorted_on`) may stand in a run of `fact` and `also_facts` against
    `cube_host` and `cube_source`.

    A run of production facts may come to write verdicts, so it takes work
    only from a Cube that could vouch for one: of its own tree for a run
    against `main`'s Cube source; else production Cube or a local server of
    `main`'s `src/cube` (only `--local-main` records a tree, and it served
    `main`'s then). That holds whatever Cube the run itself was compared on:
    production facts share their latest results, so a later production run
    can be composed from them. An unrecorded Cube may not. A dev build's run
    takes work from any recorded Cube: no verdict is written from it.

    Looser than `vouches_now`, which a verdict write applies: keeping and
    composing have no main tree at hand (reading it fetches), so any recorded
    tree passes here. The write refuses work on a tree main has since left
    (`sorted_elsewhere`, `formula_checked_elsewhere`), and a sort drops such a
    check (`stands_for_sort`) so that it runs again.
    """
    if not isinstance(on, dict):
        return False
    facts = [fact, *(also_facts or [])]
    if not all(f.split(".", 1)[0] == DEFAULT_FACT_DATASET for f in facts):
        return True
    if cube_source:
        return bool(on.get("tree")) and on.get("tree") == cube_source["tree"]
    return on.get("cube_host") == PRODUCTION_CUBE_HOST or bool(on.get("tree"))


def stands_for_sort(run: RunResult, on: object, sorted_on: dict | None) -> bool:
    """Whether a kept formula check computed on the Cube `on` still stands
    in a sort of `run` on the Cube `sorted_on` that may keep
    (`sort_may_keep`).

    `may_vouch` takes any recorded tree for a run against production Cube, so
    a check run on a tree main has since left would stand for good: its cells
    are filed, so `formula.plan` never runs it again, and every verdict write
    refuses (`formula_checked_elsewhere`). For production facts a sort keeps
    standing only a check computed on production Cube or on the tree this
    sort serves; any other is dropped and runs again on this sort's Cube.
    """
    if not isinstance(on, dict) or not may_vouch(
        on,
        fact=run.fact,
        also_facts=run.also_facts,
        cube_host=run.cube_host,
        cube_source=run.cube_source,
    ):
        return False
    facts = [run.fact, *(run.also_facts or [])]
    if not all(f.split(".", 1)[0] == DEFAULT_FACT_DATASET for f in facts):
        return True
    if on.get("cube_host") == PRODUCTION_CUBE_HOST:
        return True
    return bool(on.get("tree")) and on.get("tree") == (sorted_on or {}).get("tree")


def sort_may_keep(run: RunResult, sorted_on: dict | None) -> bool:
    """Whether a sort on the Cube `sorted_on` (`sort.sort_run`) may rewrite
    `run`'s `run.json` and keep formula checks beside its latest results
    (`may_vouch`).

    Both outlive the sort: a later verdict write reads `run.json`, and a later
    compose files a kept check's cells (`results.compose_run`).
    """
    return may_vouch(
        sorted_on,
        fact=run.fact,
        also_facts=run.also_facts,
        cube_host=run.cube_host,
        cube_source=run.cube_source,
    )


def write(
    cfg: ViewConfig,
    cache_root: Path,
    base: Path,
    own: ViewConfig | None = None,
    *,
    queried_cube: bool = False,
    served: dict | None = None,
    main_tree: Callable[[], str] | None = None,
) -> Path | None:
    """Rewrite the file's verdicts from its latest run and sort.

    Args:
        cfg: The validation file, as the command read it (`--fact-dataset`
            applied).
        cache_root: The local cache, which holds the runs and sorts.
        base: The validation file's directory: stored explanation paths are
            relative to it, and the verdicts are written beside it (`path`).
        own: The validation file as written; `cfg` when None.
        queried_cube: The command queried Cube before this write (`sort`),
            so its own session must have served the run's tree.
        served: That session's `cube_source`; None for a deployed Cube.
        main_tree: Reads main's fingerprint for the command (`main_tree_of`
            with its memo); None reads it once for this write. A write after
            Cube queries (`queried_cube`) reads it once for itself whatever
            is given: main's served files may move during a long sort.

    Returns:
        The path written, or None. A run of a dev build, or against a Cube
        serving neither production's model nor `main`'s current one, leaves
        the file as it is (`from_production`, `not_production`); so does a
        `sort` of a run against `main`'s Cube source whose own Cube served
        another tree or a deployed Cube (`SORT_ELSEWHERE`), since its
        explanations and checks queried that Cube; and so does any write from
        a sort whose recorded Cube may not vouch for the run
        (`sorted_elsewhere`), or whose `run.json` files cells from a formula
        check computed on such a Cube or on a tree main has since left
        (`formula_checked_elsewhere`). A run with no usable sort
        (`sort.checked_sort` refuses) marks the old file stale (`mark_stale`),
        since the change that asked for the write may change its verdicts.
        Stderr says why.
    """
    own = own or cfg
    if not from_production(cfg, own):
        say_dev_build(cfg)
        return None
    if queried_cube or main_tree is None:
        main_tree = main_tree_of(base)
    try:
        run, run_json = results.latest_run(cfg, cache_root)
        if why := not_production(run, own, main_tree=main_tree):
            say_not_production(cfg, why)
            return None
        if (
            queried_cube
            and run.cube_source
            and (served or {}).get("tree") != run.cube_source["tree"]
        ):
            say_not_production(cfg, SORT_ELSEWHERE)
            return None
        loaded = sort.checked_sort(run, run_json, cfg.decisions, base)
    except pipeline.Refusal as exc:
        marked = mark_stale(cfg, base)
        what = f"{marked}, marked stale," if marked else "the file"
        print(
            f"{cfg.key}: verdicts not written: {exc}; " + UNTIL_SORT.format(what=what),
            file=sys.stderr,
        )
        return None
    # After the gate, so a sort too old to use still marks the file stale; a
    # usable sort from the wrong Cube leaves it as it is.
    if why := sorted_elsewhere(run, loaded, main_tree=main_tree):
        say_not_production(cfg, why)
        return None
    if why := formula_checked_elsewhere(
        cfg, run, run_json, cache_root, main_tree=main_tree
    ):
        say_not_production(cfg, why)
        return None
    target = path(cfg, base)
    sheets = sheet_coverage.sheets_verdict(cfg, cache_root, base)
    if sheets is None:
        print(
            f"{cfg.key}: sheets not checked: no saved check; run validate",
            file=sys.stderr,
        )
    checkpoints.write_text(target, dumps(build(cfg, run, loaded, sheets=sheets)))
    return target
