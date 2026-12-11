"""`validate`: the re-key of formula fingerprints, and what it rests on.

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
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import yaml

from . import config, decisions, latest, pipeline, results, sort, verdicts
from .bq import Warehouse
from .config import Comparison, ViewConfig
from .cube_client import Cube, network_schools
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
    results.set_run_measures(run_json, {rk.comparison: rk.new for rk in rekeys})
    for rk in rekeys:
        latest.set_measure(results_dir, rk.comparison, rk.new)


def rekey_lines(rekeys: list[Rekey], path: Path) -> list[str]:
    """What to print for `rekeys`: a line per comparison, then one asking for
    the commit. Empty when there are none."""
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
