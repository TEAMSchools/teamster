"""`validate`: the re-key of formula fingerprints and what it rests on, when
the saved sort still fits, and the deployed check.

A formula decision records `fingerprints.measure`, and the comparison's saved
result records the same fingerprint. When the validator changes how it reads
Cube's formula (`pipeline.measure_fingerprint`), the same formula reads as a new
fingerprint and every decision would re-confirm for no reason. The re-key
rewrites both, under one rule: only a comparison whose SQL is unchanged since
its result (`results.stale_comparisons` does not name it) is re-keyed, since
then only the reading can explain a different fingerprint. It has 2 limits:

- It changes no key of a decision but `fingerprints.measure`, and only where
  that equals the saved fingerprint. A cause decision, a formula decision
  written before `kinds`, and a decision on another measure value are left.
- It never re-keys a comparison that is not current; its next `compare` does
  that, and its decision re-confirms through `decide`.

The proof holds because the result's `cube` fingerprint and the measure
fingerprint read one compiled cell query; a test pins that.

A `--local-main` run proves `main`'s model, not that Cube Cloud serves it: a
deploy can fail or lag. The deployed check (`deployed_step`) compiles the run's
queries on Cube Cloud too and reports where the SQL differs. It only reports.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import yaml

from . import config, decisions, latest, pipeline, results, sort, verdicts
from .bq import Warehouse
from .config import Comparison, ViewConfig
from .cube_client import (
    Cube,
    CubeError,
    CubeRefusal,
    network_schools,
    sort_school_filters,
)
from .report import RunResult


@dataclass(frozen=True)
class Rekey:
    """One comparison whose measure fingerprint is re-keyed, `old` to `new`, and
    the ids of the formula decisions that held `old`."""

    comparison: str
    old: str
    new: str
    decisions: tuple[str, ...]


def find_rekeys(
    cfg: ViewConfig,
    results: dict[str, latest.Latest],
    today: dict[str, str],
    stale: dict[str, str],
) -> list[Rekey]:
    """Each current, confirmed comparison whose saved measure fingerprint
    differs from `today`'s.

    A result saved with no measure fingerprint gets today's, and re-keys no
    decision: no decision can hold an empty value, and the result is current,
    so today's reading is the one the next formula decision keys off.

    Args:
        cfg: The validation file.
        results: Each comparison's latest result, by id.
        today: Today's measure fingerprint per comparison id; one that is
            missing or empty is not re-keyed.
        stale: `results.stale_comparisons`'s answer; a comparison it names is
            not current.

    Returns:
        A `Rekey` per comparison. Its decisions are the formula decisions
        written under the current rule (with `kinds`) whose `measure` equals
        the saved value; none when nothing was saved.
    """
    out = []
    for c in cfg.comparisons:
        held = results.get(c.id)
        new = today.get(c.id, "")
        if not c.confirmed or held is None or c.id in stale or not new:
            continue
        old = (held.data.get("measures") or {}).get(c.id, "") or ""
        if old == new:
            continue
        ids = tuple(
            d.id
            for d in cfg.decisions
            if old
            and d.formula
            and d.comparison == c.id
            and config.FORMULA_KINDS in d.fingerprints
            and d.fingerprints.get("measure") == old
        )
        out.append(Rekey(c.id, old, new, ids))
    return out


def today_measures(
    cfg: ViewConfig,
    comparisons: list[Comparison],
    *,
    cube: Cube,
    wh: Warehouse,
    schools: set[str],
) -> dict[str, str]:
    """Today's measure fingerprint per comparison id. A comparison whose SQL
    cannot be built is left out."""
    out = {}
    for c in comparisons:
        try:
            out[c.id] = pipeline.measure_fingerprint(
                cfg, c, pipeline.Expand(cfg, cube, schools, wh)
            )
        except pipeline.SQL_ERRORS:
            continue
    return out


def apply_rekeys(
    path: Path,
    cfg: ViewConfig,
    rekeys: list[Rekey],
    *,
    results_dir: Path,
    run_json: Path,
) -> None:
    """Write the re-keys: the decisions in `path` first, then `run.json`, then
    each saved result.

    The file is written whole or not at all: on any failure its original text
    is restored and nothing else is written. `find_rekeys` keys off the saved
    result, so it is written last: a failure at `run.json` or at a result
    leaves the result at the old value, and the next `find_rekeys` re-keys it
    with no decisions left to change, rewriting both again.
    """
    original = path.read_text()
    raw = {d["id"]: d for d in yaml.safe_load(original).get("decisions") or []}
    try:
        for rk in rekeys:
            for decision_id in rk.decisions:
                decision = raw[decision_id]
                decision["fingerprints"]["measure"] = rk.new
                config.write_decision(path, decision)
    except BaseException:
        config.replace_text(path, original)
        raise
    results.set_run_measures(
        run_json,
        {rk.comparison: rk.new for rk in rekeys},
        old={rk.comparison: rk.old for rk in rekeys},
    )
    for rk in rekeys:
        latest.set_measure(results_dir, rk.comparison, rk.new)


def rekey_lines(rekeys: list[Rekey], path: Path) -> list[str]:
    """What to print for `rekeys`: a line per comparison, then one asking for
    the commit when a decision was rewritten. Empty when there are none."""
    if not rekeys:
        return []
    lines = [
        f"Re-keyed {rk.comparison}: the validator's reading of its formula "
        "changed, its SQL did not; "
        + (
            f"rewrote decisions {', '.join(rk.decisions)}."
            if rk.decisions
            else "no decision held the old fingerprint."
        )
        for rk in rekeys
    ]
    if any(rk.decisions for rk in rekeys):
        lines.append(f"Commit {path} as a validation-file change.")
    return lines


def rekey_step(
    path: Path,
    cfg: ViewConfig,
    own: ViewConfig,
    *,
    cube: Cube,
    wh: Warehouse,
    cache_root: Path,
    now: datetime,
) -> list[Rekey]:
    """Find and write the re-keys of the validation file at `path`, and print
    them. Call it inside `wh.budget`: it compiles and expands, and bills only
    the network's school list.

    Args:
        path: The validation file.
        cfg: The file as the command reads it (`--fact-dataset` applied).
        own: The file as written; a run whose facts differ, or a file on a dev
            build's facts, is no production run (`verdicts.from_production`),
            and re-keys nothing.
        cube: The command's Cube.
        wh: The command's warehouse.
        cache_root: The local cache.
        now: When the SQL is built, for `results.stale_comparisons`.

    Returns:
        The re-keys written; none without a saved run of `cfg.fact` that
        `results.latest_run` reads. A file whose decisions changed since its
        run re-keys nothing here: `cli._validate` applies them, then calls
        this again.
    """
    if not verdicts.from_production(cfg, own):
        print(
            f"{cfg.view}: nothing re-keyed: decisions belong to production, and "
            f"this run reads {cfg.fact}."
        )
        return []
    results_dir = latest.folder(cache_root / cfg.key, cfg.fact)
    held = latest.read_all(results_dir, cfg.fact)
    kept = [c for c in cfg.comparisons if c.confirmed and c.id in held]
    if not kept:
        return []
    try:
        _, run_json = results.latest_run(cfg, cache_root)
    except pipeline.Refusal as exc:
        saved = results.saved_decisions_fingerprint(cfg, cache_root)
        if saved and saved != decisions.decisions_fingerprint(cfg.decisions):
            print(
                f"{cfg.view}: nothing re-keyed yet: the decisions changed since "
                "the saved run. `validate` applies them below, then re-keys."
            )
        else:
            print(f"Nothing re-keyed: {exc}.")
        return []
    schools = network_schools(wh)
    stale = results.stale_comparisons(
        cfg, kept, held, wh=wh, cube=cube, schools=schools, now=now
    )
    today = today_measures(
        cfg, [c for c in kept if c.id not in stale], cube=cube, wh=wh, schools=schools
    )
    rekeys = find_rekeys(cfg, held, today, stale)
    if rekeys:
        apply_rekeys(path, cfg, rekeys, results_dir=results_dir, run_json=run_json)
    for line in rekey_lines(rekeys, path):
        print(line)
    return rekeys


def should_sort(
    cfg: ViewConfig,
    run: RunResult,
    run_json: Path,
    *,
    base: Path,
    explanations: Path | None,
    sorted_on: dict,
) -> bool:
    """Whether the run in `run_json` needs a full sort: False only when its
    saved sort passes `sort.checked_sort` and read what a sort would read
    today (`sort.INPUTS_KEY` equals `sort.inputs_digest`). A sort narrowed by
    `--comparison`, or run without explanations, recorded no digest, so the
    run is sorted.

    Args:
        cfg: The validation file.
        run: Its latest run (`results.latest_run`).
        run_json: The `run.json` that run came from.
        base: The validation file's directory.
        explanations: The file's explanations folder (`explain.explanations_dir`);
            None for a sort without them, which records no digest.
        sorted_on: The Cube a sort would run on, as `sort.sort_run` takes it.
    """
    try:
        loaded = sort.checked_sort(run, run_json, cfg.decisions, base)
    except pipeline.Refusal:
        return True
    return loaded.get(sort.INPUTS_KEY) != sort.inputs_digest(
        run, explanations, sorted_on
    )


# --- the deployed check -------------------------------------------------------

DEPLOYED_FILE = "deployed.json"
NOT_LOCAL_MAIN = "Cube Cloud was queried directly; main's model was not checked."
# The errors that mean a Cube cannot compile a comparison's query.
COMPILE_ERRORS = (CubeError, CubeRefusal, pipeline.Refusal)


@dataclass(frozen=True)
class Deployed:
    """What Cube Cloud at `cube_host` compiles for a run checked against the
    local server of `main`'s `src/cube` at `tree`: the comparison ids it
    compiles the same and differently, and each it cannot compile with Cube
    Cloud's reason."""

    cube_host: str
    tree: str
    same: tuple[str, ...]
    differs: tuple[str, ...]
    cannot_compile: tuple[tuple[str, str], ...]


def _queries(cfg: ViewConfig, c: Comparison) -> list[dict]:
    """The queries `compare` compiles for `c` with no cut: its cells, and its
    rows when it has `rows`."""
    queries = [pipeline.cell_query(cfg.view, c, {})]
    if c.rows is not None:
        queries.append(pipeline.row_query(cfg.view, c))
    return queries


def _fingerprints(
    cfg: ViewConfig, cube: Cube, queries: list[dict], schools: set[str]
) -> list[str]:
    """Each query's SQL as `cube` compiles it, fingerprinted with its school
    filters sorted, since the school list has no order."""
    return [
        decisions.sql_fingerprint(
            sort_school_filters(pipeline._cube_sql(cfg, cube, q, schools))
        )
        for q in queries
    ]


def deployed_check(
    cfg: ViewConfig,
    comparisons: list[Comparison],
    *,
    local: Cube,
    cloud: Cube,
    schools: set[str],
    cloud_host: str,
    tree: str,
) -> Deployed:
    """Compile each comparison's queries on both Cubes and compare the SQL.
    Compiles only: nothing is expanded and BigQuery runs nothing.

    Args:
        cfg: The validation file.
        comparisons: The comparisons to check.
        local: The local server of `main`'s `src/cube`.
        cloud: Cube Cloud, signed for the same email.
        schools: The network's schools, for `cube_client.refuse_unless_safe`.
        cloud_host: Cube Cloud's host, recorded in the outcome.
        tree: The tree the local server serves, recorded in the outcome.

    Returns:
        The outcome. A comparison the local server cannot compile is left
        out: there is nothing to compare Cube Cloud's SQL with.
    """
    same, differs, cannot = [], [], []
    for c in comparisons:
        queries = _queries(cfg, c)
        try:
            ours = _fingerprints(cfg, local, queries, schools)
        except COMPILE_ERRORS:
            continue
        try:
            theirs = _fingerprints(cfg, cloud, queries, schools)
        except COMPILE_ERRORS as exc:
            cannot.append((c.id, str(exc)))
            continue
        (same if ours == theirs else differs).append(c.id)
    return Deployed(cloud_host, tree, tuple(same), tuple(differs), tuple(cannot))


def deployed_lines(d: Deployed) -> list[str]:
    """What to print for `d`: 1 summary line, then 1 line per comparison Cube
    Cloud compiles differently or cannot compile."""
    total = len(d.same) + len(d.differs) + len(d.cannot_compile)
    return [
        f"Cube Cloud ({d.cube_host}) compiles {len(d.same)} of {total} "
        "comparisons the same.",
        *(
            f"{c}: Cube Cloud compiles it differently; its deploy may lag main."
            for c in d.differs
        ),
        *(f"{c}: Cube Cloud cannot compile it: {why}" for c, why in d.cannot_compile),
    ]


def write_deployed(run_json: Path, d: Deployed) -> None:
    """Write `d` beside `run_json` as `DEPLOYED_FILE`: the host, the tree and
    the comparison ids. Cube Cloud's reasons are left out: they can quote
    SQL."""
    out = {
        "cube_host": d.cube_host,
        "tree": d.tree,
        "same": list(d.same),
        "differs": list(d.differs),
        "cannot_compile": [c for c, _ in d.cannot_compile],
    }
    (run_json.parent / DEPLOYED_FILE).write_text(json.dumps(out, indent=2) + "\n")


_USERINFO = re.compile(r"(?<=://)[^/@\s]+@")


def _no_userinfo(exc: BaseException) -> str:
    """The error's text with any `user:password@` cut from the URLs in it."""
    return _USERINFO.sub("", str(exc))


def _why_not_deployed(
    cfg: ViewConfig, own: ViewConfig, *, unset: list[str], cloud_host: str
) -> str:
    """Why the deployed check does not run on a `--local-main` run; empty
    when it does."""
    if not verdicts.from_production(cfg, own):
        return f"this run reads {cfg.fact}, a dev build Cube Cloud does not serve"
    if unset:
        # Fixed text, never the names passed in: one of them is the secret's
        # variable, and code scanning reads any text built from it as the
        # secret being logged.
        return "set CUBE_REST_URL and CUBE_API_SECRET to check it"
    if cloud_host != verdicts.PRODUCTION_CUBE_HOST:
        return f"the Cube URL names {cloud_host or 'no host'}, not production Cube"
    return ""


def deployed_step(
    cfg: ViewConfig,
    own: ViewConfig,
    *,
    local_main: bool,
    local: Cube,
    tree: str,
    cloud: Callable[[], Cube],
    cloud_host: Callable[[], str],
    unset: list[str],
    warehouse: Callable[[], Warehouse],
    max_usd: float,
    cache_root: Path,
) -> Deployed | None:
    """`validate`'s last step: whether Cube Cloud compiles what the local
    server of `main`'s `src/cube` compiled, for each confirmed comparison of
    the latest run whose result is current (not `missing`, not `skipped`).

    It reports only: it changes no verdict, no exit code and no committed
    file, and bills only the network's school list. It runs on a production
    run (`verdicts.from_production`) with `--local-main`, both Cube Cloud
    variables set, and the URL on `verdicts.PRODUCTION_CUBE_HOST`; otherwise,
    and on any error, it prints `Cube Cloud not checked` and why.

    Args:
        cfg: The validation file as the command reads it.
        own: The file as written.
        local_main: The command ran with `--local-main`.
        local: The session's Cube, the local server.
        tree: The tree that server serves.
        cloud: Builds the Cube Cloud client; called only when the check runs.
        cloud_host: Reads the Cube URL's host; called only with `--local-main`.
        unset: The Cube Cloud variables that are unset.
        warehouse: Builds the warehouse for the school list.
        max_usd: The command's cap per step.
        cache_root: The local cache.

    Returns:
        The outcome, also written beside `run.json` (`write_deployed`); None
        when the check did not run.
    """
    if not local_main:
        print(NOT_LOCAL_MAIN)
        return None
    try:
        host = cloud_host()
        if why := _why_not_deployed(cfg, own, unset=unset, cloud_host=host):
            print(f"Cube Cloud not checked: {why}.")
            return None
        try:
            run, run_json = results.latest_run(cfg, cache_root)
        except pipeline.Refusal as exc:
            print(f"Cube Cloud not checked: {exc}")
            return None
        gone = set(run.missing) | {s["comparison"] for s in run.skipped}
        kept = [c for c in cfg.comparisons if c.confirmed and c.id not in gone]
        if not kept:
            print(
                "Cube Cloud not checked: no confirmed comparison has a current result."
            )
            return None
        wh = warehouse()
        with wh.budget(max_usd):
            schools = network_schools(wh)
        d = deployed_check(
            cfg,
            kept,
            local=local,
            cloud=cloud(),
            schools=schools,
            cloud_host=host,
            tree=tree,
        )
        write_deployed(run_json, d)
    except Exception as exc:
        # The check only reports, so no error of its own may end the command.
        # An error can quote the Cube URL, so any user and password in it
        # are cut before the line prints.
        print(f"Cube Cloud not checked: {type(exc).__name__}: {_no_userinfo(exc)}")
        return None
    for line in deployed_lines(d):
        print(line)
    return d
