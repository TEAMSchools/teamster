"""Sheet entries in the result file, and measure verdicts in the Cube YAML.

Each production run, whole or `--sheet`, writes 1 entry per sheet it checked
into `src/cube/match/results/<dashboard>.json`, keeping the entries of sheets it
did not check. An entry is current while the fingerprints it was checked under
still hold (its measures' SQL, their marts, and the rules that apply to the
sheet), so verdicts add up across runs and a sheet is rerun only when what it
rests on changed. Entries hold counts-free facts only: states, reason codes,
member names, filter captions and fingerprints.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import model_meta
from .dashfile import Dashboard
from .run import RunResult
from .verdicts import STATES, SheetVerdict, combine, measure_states, measures_of


def rules_fingerprint(d: Dashboard, sheet: str) -> str:
    """Fingerprint the rules that apply to a sheet; "" when none do.

    A new, removed or reworded rule changes what the sheet's verdict should be,
    so it makes the sheet's entry pending.
    """
    applied = sorted(
        (
            {
                "id": r.id,
                "text": r.text,
                "higher": r.higher,
                "students": r.students,
                "expected": list(r.expected),
                "kind": r.kind,
            }
            for r in d.rules
            if sheet in r.sheets
        ),
        key=lambda r: r["id"],
    )
    if not applied:
        return ""
    return hashlib.sha256(json.dumps(applied, sort_keys=True).encode()).hexdigest()[:16]


def rules_fingerprints(d: Dashboard) -> dict[str, str]:
    """Each unskipped sheet's rules fingerprint."""
    return {s.name: rules_fingerprint(d, s.name) for s in d.sheets if not s.skip}


def entries(
    d: Dashboard,
    r: RunResult,
    verdicts: dict[str, SheetVerdict],
    fingerprints: dict[str, str],
    mart_fps: dict[str, str],
    today: str,
) -> dict[str, dict]:
    """Return 1 entry per checked sheet of the run's dashboard file.

    Args:
        d: The dashboard file the run checked (only the sheets it ran).
        r: The run.
        verdicts: Each sheet's verdict, from `verdicts.sheet_verdicts`.
        fingerprints: Each measure's compiled-SQL fingerprint.
        mart_fps: Each measure's mart fingerprint.
        today: The check date, `YYYY-MM-DD`.
    """
    out = {}
    for sheet in d.sheets:
        if sheet.skip or sheet.name not in verdicts:
            continue
        v = verdicts[sheet.name]
        measures = measures_of(sheet)
        out[sheet.name] = {
            "checked_on": today,
            "state": v.state,
            "reasons": list(v.reasons),
            "measures": measures,
            "sliced_by": list(sheet.cube_query.get("dimensions") or [])
            + [f.caption for f in sheet.filters if f.member],
            "missing_in_cube": list(r.missing_in_cube.get(sheet.name, [])),
            "rules_fingerprint": rules_fingerprint(d, sheet.name),
            # A measure the model lacks has no fingerprint; it never holds
            # the entry back from being current.
            "fingerprints": {m: fingerprints[m] for m in measures if m in fingerprints},
            "mart_fingerprints": {m: mart_fps[m] for m in measures if m in mart_fps},
        }
    return out


def merge(
    old: dict | None,
    new_entries: dict[str, dict],
    run_json: dict,
    partial: bool = False,
) -> dict:
    """Return the result with every earlier entry this run did not replace.

    A partial run checks some sheets only, so it keeps the last full run's
    dashboard-level summary (`validated`, `checked_at`, `sheets` and the rest)
    and adds only its entries.
    """
    kept = dict((old or {}).get("entries") or {})
    kept.update(new_entries)
    base = old if partial and old else run_json
    return {**{k: v for k, v in base.items() if k != "entries"}, "entries": kept}


def current_states(
    result: dict,
    fingerprints: dict[str, str],
    mart_fps: dict[str, str],
    rules_fps: dict[str, str] | None = None,
) -> dict[str, str]:
    """Return each sheet's state, for entries whose fingerprints all still hold.

    With `rules_fps` (from `rules_fingerprints`), an entry also needs the rules
    fingerprint it was checked under; an entry from before rules were
    fingerprinted reads "", which holds only where no rule applies.
    """
    out = {}
    for name, e in (result.get("entries") or {}).items():
        if rules_fps is not None and e.get("rules_fingerprint", "") != rules_fps.get(
            name, ""
        ):
            continue
        if all(
            fingerprints.get(m) == fp for m, fp in (e.get("fingerprints") or {}).items()
        ) and all(
            mart_fps.get(m) == fp
            for m, fp in (e.get("mart_fingerprints") or {}).items()
        ):
            out[name] = e["state"]
    return out


def apply_to_model(
    d: Dashboard,
    states: dict[str, str],
    dashboard_key: str,
    today: str,
    model_dir: Path,
    marts_dir: Path,
    fingerprints: dict[str, str],
    mart_fps: dict[str, str],
) -> list[tuple[str, str, str]]:
    """Write each measure's verdict on this dashboard into its Cube YAML.

    Only measures on a sheet with a current entry are written; the rest keep
    whatever they hold. Other dashboards' verdicts stay, and `state` combines
    them all.

    Args:
        d: The whole dashboard file, every sheet.
        states: Each sheet's current state, from `current_states`.
        dashboard_key: The dashboard file's key.
        today: The check date, `YYYY-MM-DD`.
        model_dir: `src/cube/model`.
        marts_dir: `src/dbt/kipptaf/models/marts`.
        fingerprints: Each measure's compiled-SQL fingerprint.
        mart_fps: Each measure's mart fingerprint.

    Returns:
        (view member, state before or "", state after) per measure written.
    """
    touched = {
        m for s in d.sheets if not s.skip and s.name in states for m in measures_of(s)
    }
    # 1 cube measure can reach a dashboard through several views; its verdict
    # there is the worst of them, written once.
    by_measure: dict[tuple[str, str], list] = {}
    for m, state in measure_states(d, states).items():
        if m not in touched:
            continue
        try:
            loc = model_meta.locate(m, model_dir, marts_dir)
        except ValueError:
            continue  # cube-match printed it; its sheets still hold other measures
        by_measure.setdefault((loc.cube, loc.measure), []).append((m, state, loc))
    changes = []
    for views in by_measure.values():
        m, _, loc = views[0]
        old = model_meta.read_validation(loc) or {}
        state = combine(s for _, s, _ in views)
        dashboards = {**(old.get("dashboards") or {}), dashboard_key: state}
        block = {
            "state": combine(dashboards.values()),
            "checked_on": today,
            "dashboards": dashboards,
            "sql_fingerprints": {
                **(old.get("sql_fingerprints") or {}),
                **{vm.split(".", 1)[0]: fingerprints.get(vm, "") for vm, _, _ in views},
            },
            "mart_fingerprint": mart_fps.get(m, ""),
        }
        if block != old:
            model_meta.write_validation(loc, block)
            changes.append((m, old.get("state", ""), block["state"]))
    return changes


def sheets_for(d: Dashboard, measures: list[str]) -> list[str]:
    """Return the unskipped sheets that show any of the measures, in file order."""
    shown = {m for s in d.sheets if not s.skip for m in measures_of(s)}
    unknown = sorted(set(measures) - shown)
    if unknown:
        raise ValueError(f"no sheet shows {', '.join(unknown)}")
    return [
        s.name for s in d.sheets if not s.skip and set(measures_of(s)) & set(measures)
    ]


def pending(
    d: Dashboard,
    result: dict | None,
    fingerprints: dict[str, str],
    mart_fps: dict[str, str],
) -> list[str]:
    """Return the unskipped sheets with no current entry, in file order.

    A sheet with a formula still `draft` is left out: until it is confirmed, a
    check can only read it `blocked`, so running it spends BigQuery for nothing.
    """
    current = current_states(
        result or {}, fingerprints, mart_fps, rules_fingerprints(d)
    )
    return [
        s.name
        for s in d.sheets
        if not s.skip and s.name not in current and not _draft(s)
    ]


def _draft(sheet) -> bool:
    return any(f.confirmed_on == "draft" for f in sheet.formulas)


def status_text(
    d: Dashboard,
    result: dict | None,
    fingerprints: dict[str, str],
    mart_fps: dict[str, str],
) -> str:
    """Return the to-do list: each measure's state, worst first, then each
    Missing in Cube filter once with the sheets that need it."""
    entries = (result or {}).get("entries") or {}
    current = current_states(
        result or {}, fingerprints, mart_fps, rules_fingerprints(d)
    )
    live = [s for s in d.sheets if not s.skip]
    drafts = {s.name for s in live if _draft(s) and s.name not in current}
    states = measure_states(d, current)
    order = {s: i for i, s in enumerate(STATES)}
    lines = [f"{d.key}: {len(current)}/{len(live)} sheets current", ""]
    for m in sorted(states, key=lambda m: (order[states[m]], m)):
        showing = [s.name for s in live if m in measures_of(s)]
        done = [n for n in showing if n in current]
        reasons = sorted(
            {r for n in done for r in entries.get(n, {}).get("reasons") or []}
        )
        lines.append(
            f"{m}  {states[m]}  {len(done)}/{len(showing)} sheets"
            + (f"  {', '.join(reasons)}" if reasons else "")
        )
        left = [n for n in showing if n not in current and n not in drafts]
        waiting = [n for n in showing if n in drafts]
        if left:
            lines.append(f"    to run: {', '.join(left)}")
        if waiting:
            lines.append(f"    waiting on formula confirmation: {', '.join(waiting)}")
    missing: dict[str, list[str]] = {}
    for s in live:
        captions = [
            f.caption
            for f in s.filters
            if not f.member and f.missing_in_cube != "not_needed"
        ] + list(entries.get(s.name, {}).get("missing_in_cube") or [])
        for caption in dict.fromkeys(captions):
            missing.setdefault(caption, []).append(s.name)
    if missing:
        lines += ["", "Missing in Cube"]
        lines += [f"- {c}: {', '.join(names)}" for c, names in sorted(missing.items())]
    return "\n".join(lines) + "\n"
