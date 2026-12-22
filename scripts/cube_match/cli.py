"""cube-match commands: `members`, `workbook`, `setup`, `check`, `status`,
`reset`, `publish`.

`members`, `setup` and `check` need credentials: run them through a throwaway
pytest runner in the main checkout, where the secrets fixture loads Tableau and
`CUBE_API_SECRET` (the `cube-match` skill shows the runner). `workbook`,
`status`, `reset` and `publish` need none.

The Cube viewer comes from `CUBE_MATCH_EMAIL`: a viewer with network-wide
access, so no row-level filter narrows a check. It is set in the runner, never
committed.
"""

from __future__ import annotations

import argparse
import dataclasses
import functools
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from . import dashfile, model_meta, publish, report, results
from . import run as run_mod
from . import verdicts
from .cube import Cube
from .warehouse import Warehouse
from .workbook import read

REPO = Path(__file__).resolve().parents[2]
# Only a run against production Cube writes verdicts; asana_sync.py names the
# same host.
PRODUCTION_CUBE_HOST = "safe-hollsopple.gcp-us-central1.cubecloudapp.dev"


def verdict_dirs() -> tuple[Path, Path, Path, Path]:
    """Return (repo, Cube model dir, marts dir, Cube dir) for measure verdicts."""
    return (
        REPO,
        REPO / "src" / "cube" / "model",
        REPO / "src" / "dbt" / "kipptaf" / "models" / "marts",
        REPO / "src" / "cube",
    )


def make_cube(args) -> Cube:
    """Build the Cube client from the environment, or `--cube-url` for a local Cube."""
    url = getattr(args, "cube_url", None) or os.environ.get("CUBE_REST_URL", "")
    missing = [
        n
        for n, v in (
            ("CUBE_REST_URL", url),
            ("CUBE_API_SECRET", os.environ.get("CUBE_API_SECRET")),
            ("CUBE_MATCH_EMAIL", os.environ.get("CUBE_MATCH_EMAIL")),
        )
        if not v
    ]
    if missing:
        raise SystemExit(f"set {', '.join(missing)} (run through the pytest runner)")
    return Cube(url, os.environ["CUBE_API_SECRET"], os.environ["CUBE_MATCH_EMAIL"])


def make_warehouse() -> Warehouse:
    """Build the BigQuery helper."""
    return Warehouse()


def make_tableau():
    """Sign in to Tableau from the environment."""
    from .tableau import Tableau, sign_in_from_env

    return Tableau(sign_in_from_env(), sign_in=sign_in_from_env)


def workbook_published(d: dashfile.Dashboard) -> datetime:
    """Read the workbook's last-published time from Tableau."""
    return make_tableau().published_at(d.workbook)


@functools.cache
def _workbook_sheets(workbook_id: str) -> tuple:
    from . import workbook

    return tuple(workbook.read(make_tableau().download(workbook_id)))


def published_sheets(d: dashfile.Dashboard) -> list[str]:
    """Read the names of every sheet the workbook publishes, from Tableau."""
    return [s.name for s in _workbook_sheets(d.workbook)]


def published_filters(d: dashfile.Dashboard) -> dict[str, list[dict]]:
    """Read each published sheet's filters and their defaults, from Tableau."""
    return {s.name: list(s.filters) for s in _workbook_sheets(d.workbook)}


def sheet_fingerprints(d: dashfile.Dashboard) -> dict[str, str]:
    """Read each published sheet's calculation fingerprint, from Tableau."""
    return {s.name: s.fingerprint for s in _workbook_sheets(d.workbook)}


def _load(path: str) -> dashfile.Dashboard | None:
    d = dashfile.load(Path(path))
    problems = dashfile.validate(d)
    if problems:
        print("The dashboard file needs fixing first:", file=sys.stderr)
        for p in problems:
            print(f"- {p}", file=sys.stderr)
        return None
    return d


def _members(args) -> int:
    """Write Cube's members, with the host they came from, for asana_sync's --members."""
    cube = make_cube(args)
    members = cube.members()
    out = {
        "cube_host": cube.host,
        "members": [
            {
                "name": n,
                "view": bool(v.get("view")),
                "kind": v["kind"],
                "type": v["type"],
            }
            for n, v in sorted(members.items())
        ],
    }
    Path(args.out).write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"{len(members)} members written to {args.out}")
    return 0


def _workbook(args) -> int:
    sheets = read(Path(args.twb).read_text(encoding="utf-8"))
    print(json.dumps([dataclasses.asdict(s) for s in sheets], indent=1))
    return 0


def _only(d: dashfile.Dashboard, names: list[str]) -> bool:
    """Keep only the named sheets; False when a name matches none."""
    if not names:
        return True
    missing = set(names) - {s.name for s in d.sheets}
    if missing:
        print(f"No sheet named {', '.join(sorted(missing))}", file=sys.stderr)
        return False
    d.sheets = [s for s in d.sheets if s.name in set(names) and not s.skip]
    return True


def _setup(args) -> int:
    from . import setup_sheets

    d = _load(args.file)
    if d is None or not _only(d, args.sheet):
        return 2
    for s in setup_sheets.setup(d, make_tableau(), make_warehouse()):
        state = "reproduces its exports" if s.matched else "does NOT reproduce"
        print(f"- {s.sheet}: {state} ({s.exports} exports)")
        for m in s.mismatches:
            print(f"    {m}")
    return 0


def _check(args) -> int:
    if args.cube_url and args.target == "production":
        print(
            "A local Cube is a branch check: pass --target <branch>, so its result "
            "is never written as the production result.",
            file=sys.stderr,
        )
        return 2
    d = _load(args.file)
    if d is None:
        return 2
    full = dataclasses.replace(d, sheets=list(d.sheets))
    partial = bool(args.sheet or args.measure or args.pending)
    if partial:
        wanted = {s.name for s in d.sheets}
        if args.sheet:
            missing = set(args.sheet) - wanted
            if missing:
                print(f"No sheet named {', '.join(sorted(missing))}", file=sys.stderr)
                return 2
            wanted &= set(args.sheet)
        if args.measure:
            try:
                wanted &= set(results.sheets_for(d, args.measure))
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 2
        if args.pending:
            _, fps, mart_fps = _fingerprints(full)
            wanted &= set(results.pending(full, _result(args, d), fps, mart_fps))
        d.sheets = [s for s in d.sheets if s.name in wanted and not s.skip]
        if not d.sheets:
            print(
                "Nothing to check: every selected sheet is current or waiting on "
                "formula confirmation."
            )
            return 0
    try:
        published = workbook_published(d)
    except Exception as exc:  # noqa: BLE001 - the run reports it instead
        print(f"Could not read the workbook date from Tableau: {exc}", file=sys.stderr)
        published = None
    if partial:
        sheets: list[str] | None = []  # a partial run never validates
    else:
        try:
            sheets = published_sheets(d)
        except Exception as exc:  # noqa: BLE001 - the run reports it instead
            print(f"Could not read the published sheets: {exc}", file=sys.stderr)
            sheets = None
    try:
        fps: dict[str, str] | None = sheet_fingerprints(d)
    except Exception:  # noqa: BLE001 - freshness falls back to the publish date
        fps = None
    try:
        filters: dict[str, list[dict]] | None = published_filters(d)
    except Exception:  # noqa: BLE001 - the sheet list check already reports it
        filters = None
    r = run_mod.run(
        d,
        make_cube(args),
        make_warehouse(),
        published,
        args.target,
        budget_s=args.budget,
        seed=args.seed,
        published_sheets=sheets,
        sheet_fingerprints=fps,
        partial=partial,
        published_filters=filters,
    )
    print(report.render(r))
    if partial:
        print(
            "This run checked only the named sheets, so it cannot validate the "
            "whole dashboard; its sheets' verdicts still count."
        )
    if args.target == "production":
        _write_verdicts(args, full, d, r)
    return 0


def _write_verdicts(args, full: dashfile.Dashboard, d: dashfile.Dashboard, r) -> None:
    """Write the run's sheet entries and each measure's verdict.

    Refuses when the checkout's Cube model or a measure's mart differs from
    origin/main: the fingerprints would then describe SQL the run never
    tested.
    """
    if r.cube_host != PRODUCTION_CUBE_HOST:
        print(
            f"No verdicts written: {r.cube_host or 'this Cube'} is not production's Cube."
        )
        return
    repo, model_dir, marts_dir, _ = verdict_dirs()
    if not model_meta.fetch_main(repo):
        print("Warning: could not fetch origin/main; comparing with the local copy.")
    locs = _locate(full)
    marts = sorted({loc.mart_file for loc in locs.values() if loc.mart_file})
    differ = model_meta.differs_from_main([model_dir, *marts], repo)
    if differ:
        print(
            "No verdicts written: "
            + ", ".join(str(p) for p in differ)
            + " differs from origin/main, so its fingerprints would describe "
            "SQL this run did not test."
        )
        return
    today = datetime.now().date().isoformat()
    out = _result_path(args, d)
    old = _result(args, d)
    partial = len([s for s in d.sheets if not s.skip]) < len(
        [s for s in full.sheets if not s.skip]
    )
    try:
        _, fps, mart_fps = _fingerprints(full, locs)
    except RuntimeError as exc:
        # The run's own result still counts; only its verdicts are lost.
        print(f"No verdicts written: {exc}")
        result = results.merge(old, {}, report.result_json(r), partial)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
        print(f"Result written to {out}")
        return
    new = results.entries(d, r, verdicts.sheet_verdicts(d, r), fps, mart_fps, today)
    result = results.merge(old, new, report.result_json(r), partial)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(f"Result written to {out}")
    states = results.current_states(
        result, fps, mart_fps, results.rules_fingerprints(full)
    )
    changes = results.apply_to_model(
        full, states, d.key, today, model_dir, marts_dir, fps, mart_fps
    )
    for m, before, after in changes:
        print(f"{m}: {before or '(none)'} -> {after}")


def _locate(full: dashfile.Dashboard) -> dict:
    """Locate each measure the dashboard shows; print the ones the model lacks."""
    _, model_dir, marts_dir, _ = verdict_dirs()
    measures = sorted(
        {m for s in full.sheets if not s.skip for m in verdicts.measures_of(s)}
    )
    locs = {}
    for m in measures:
        try:
            locs[m] = model_meta.locate(m, model_dir, marts_dir)
        except ValueError as exc:
            print(f"No verdict for {m}: {exc}")
    return locs


def _fingerprints(full: dashfile.Dashboard, locs: dict | None = None):
    """Return (locations, SQL fingerprints, mart fingerprints) of its measures."""
    locs = _locate(full) if locs is None else locs
    fps = model_meta.sql_fingerprints(sorted(locs), verdict_dirs()[3])
    mart_fps = {
        m: model_meta.mart_fingerprint(loc.mart_file)
        for m, loc in locs.items()
        if loc.mart_file
    }
    return locs, fps, mart_fps


def _result_path(args, d: dashfile.Dashboard) -> Path:
    return Path(args.file).parent / "results" / f"{d.key}.json"


def _result(args, d: dashfile.Dashboard) -> dict | None:
    path = _result_path(args, d)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _status(args) -> int:
    d = _load(args.file)
    if d is None:
        return 2
    _, fps, mart_fps = _fingerprints(d)
    print(results.status_text(d, _result(args, d), fps, mart_fps), end="")
    return 0


def _reset(args) -> int:
    repo, model_dir, marts_dir, cube_dir = verdict_dirs()
    found = model_meta.stale(model_dir, marts_dir, cube_dir)
    for loc, why in found:
        old = model_meta.read_validation(loc) or {}
        # Every dashboard's verdict rests on the changed SQL, so none survives.
        block = dict(
            old,
            state="in_progress",
            dashboards=dict.fromkeys(old.get("dashboards") or {}, "in_progress"),
        )
        model_meta.write_validation(loc, block)
        print(f"{loc.view_member}: in_progress ({why} changed)")
    if not found:
        print("Every verdict rests on current SQL.")
    return 0


def _publish(args) -> int:
    d = _load(args.file)
    if d is None:
        return 2
    result_path = Path(args.file).parent / "results" / f"{d.key}.json"
    result = json.loads(result_path.read_text(encoding="utf-8"))
    page = Path(args.docs_dir) / f"{d.key}.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    try:
        _, fps, mart_fps = _fingerprints(d)
        current = results.current_states(
            result, fps, mart_fps, results.rules_fingerprints(d)
        )
    except RuntimeError as exc:
        print(f"Counting every entry, current or not: {exc}")
        current = None
    page.write_text(publish.docs_page(d, result, current), encoding="utf-8")
    print(f"Docs page written to {page}\n\nai_context drafts:")
    for member, note in publish.ai_context(d).items():
        print(f"- {member}: {note}")
    print(f"\nAsana update:\n{publish.asana_text(d, result, current)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run one command; returns 0 whenever a report printed, validated or not."""
    parser = argparse.ArgumentParser(prog="cube_match", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("members", help="list Cube's members as JSON")
    p.add_argument("--out", required=True)
    p.add_argument("--cube-url")
    p.set_defaults(fn=_members)

    p = sub.add_parser("workbook", help="list a workbook's published sheets, offline")
    p.add_argument("twb")
    p.set_defaults(fn=_workbook)

    p = sub.add_parser("setup", help="check each sheet's SQL against Tableau exports")
    p.add_argument("file")
    p.add_argument(
        "--sheet",
        action="append",
        default=[],
        help="set up only this sheet; repeat it; for a new or changed sheet",
    )
    p.set_defaults(fn=_setup)

    p = sub.add_parser("check", help="run the check and print the report")
    p.add_argument("file")
    p.add_argument("--target", default="production", help="production or a branch name")
    p.add_argument("--budget", type=int, default=900, help="seconds")
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--cube-url", help="a local Cube's REST URL, for a branch")
    p.add_argument(
        "--sheet",
        action="append",
        default=[],
        help="check only this sheet; repeat it",
    )
    p.add_argument(
        "--measure",
        action="append",
        default=[],
        help="check every sheet that shows this <view.member>; repeat it",
    )
    p.add_argument(
        "--pending",
        action="store_true",
        help="check only sheets with no current verdict",
    )
    p.set_defaults(fn=_check)

    p = sub.add_parser(
        "status", help="list each measure's verdict and what is left, offline"
    )
    p.add_argument("file")
    p.set_defaults(fn=_status)

    p = sub.add_parser(
        "reset", help="set each verdict resting on changed SQL to in_progress"
    )
    p.set_defaults(fn=_reset)

    p = sub.add_parser(
        "publish", help="write the docs page, draft ai_context and Asana"
    )
    p.add_argument("file")
    p.add_argument("--docs-dir", default="docs/cube-match")
    p.set_defaults(fn=_publish)

    args = parser.parse_args(argv)
    return args.fn(args)
