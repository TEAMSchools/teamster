"""Sheet entries in the result file, and measure verdicts in the Cube YAML.

Each production run, whole or `--sheet`, writes 1 entry per sheet it checked
into `src/cube/match/results/<dashboard>.json`, keeping the entries of sheets it
did not check. An entry is current while the fingerprints it was checked under
still hold, so verdicts add up across runs and a sheet is rerun only when what
it rests on changed. Entries hold counts-free facts only: states, reason codes,
member names, filter captions and fingerprints.
"""

from __future__ import annotations

from pathlib import Path

from . import model_meta
from .dashfile import Dashboard
from .run import RunResult
from .verdicts import SheetVerdict, combine, measure_states, measures_of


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
            "fingerprints": {m: fingerprints.get(m, "") for m in measures},
            "mart_fingerprints": {m: mart_fps.get(m, "") for m in measures},
        }
    return out


def merge(old: dict | None, new_entries: dict[str, dict], run_json: dict) -> dict:
    """Return this run's result with every earlier entry it did not replace."""
    kept = dict((old or {}).get("entries") or {})
    kept.update(new_entries)
    return {**run_json, "entries": kept}


def current_states(
    result: dict, fingerprints: dict[str, str], mart_fps: dict[str, str]
) -> dict[str, str]:
    """Return each sheet's state, for entries whose fingerprints all still hold."""
    out = {}
    for name, e in (result.get("entries") or {}).items():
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
    changes = []
    for m, state in measure_states(d, states).items():
        if m not in touched:
            continue
        loc = model_meta.locate(m, model_dir, marts_dir)
        old = model_meta.read_validation(loc) or {}
        view = m.split(".", 1)[0]
        dashboards = {**(old.get("dashboards") or {}), dashboard_key: state}
        block = {
            "state": combine(dashboards.values()),
            "checked_on": today,
            "dashboards": dashboards,
            "sql_fingerprints": {
                **(old.get("sql_fingerprints") or {}),
                view: fingerprints.get(m, ""),
            },
            "mart_fingerprint": mart_fps.get(m, ""),
        }
        if block != old:
            model_meta.write_validation(loc, block)
            changes.append((m, old.get("state", ""), block["state"]))
    return changes
