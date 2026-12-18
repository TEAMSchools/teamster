"""cube-match commands: `members`, `workbook`, `setup`, `check`, `publish`.

`members`, `setup` and `check` need credentials: run them through a throwaway
pytest runner in the main checkout, where the secrets fixture loads Tableau and
`CUBE_API_SECRET` (the `cube-match` skill shows the runner). `workbook` and
`publish` need none.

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
import urllib.parse
from datetime import datetime
from pathlib import Path

from . import dashfile, publish, report
from . import run as run_mod
from .cube import Cube
from .warehouse import Warehouse
from .workbook import read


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
    members = make_cube(args).members()
    url = getattr(args, "cube_url", None) or os.environ.get("CUBE_REST_URL", "")
    out = {
        "cube_host": urllib.parse.urlparse(url).hostname,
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
    partial = bool(args.sheet)
    if partial:
        wanted = set(args.sheet)
        missing = wanted - {s.name for s in d.sheets}
        if missing:
            print(f"No sheet named {', '.join(sorted(missing))}", file=sys.stderr)
            return 2
        d.sheets = [s for s in d.sheets if s.name in wanted and not s.skip]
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
            "dashboard and writes no result file."
        )
    elif args.target == "production":
        out = Path(args.file).parent / "results" / f"{d.key}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(report.result_json(r), indent=1) + "\n", encoding="utf-8"
        )
        print(f"Result written to {out}")
    return 0


def _publish(args) -> int:
    d = _load(args.file)
    if d is None:
        return 2
    result_path = Path(args.file).parent / "results" / f"{d.key}.json"
    result = json.loads(result_path.read_text(encoding="utf-8"))
    page = Path(args.docs_dir) / f"{d.key}.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(publish.docs_page(d, result), encoding="utf-8")
    print(f"Docs page written to {page}\n\nai_context drafts:")
    for member, note in publish.ai_context(d).items():
        print(f"- {member}: {note}")
    print(f"\nAsana update:\n{publish.asana_text(d, result)}")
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
        help="check only this sheet; repeat it; for building, never for validating",
    )
    p.set_defaults(fn=_check)

    p = sub.add_parser(
        "publish", help="write the docs page, draft ai_context and Asana"
    )
    p.add_argument("file")
    p.add_argument("--docs-dir", default="docs/cube-match")
    p.set_defaults(fn=_publish)

    args = parser.parse_args(argv)
    return args.fn(args)
