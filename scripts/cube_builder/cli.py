"""cube-builder commands: `members`, `inventory-workbook`, `inventory`.

`members` needs Cube credentials: run it through the cube-match skill's
throwaway pytest runner. `inventory-workbook` and `inventory` read local files
only.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
from pathlib import Path

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError

from . import inventory as inventory_mod
from . import members as members_mod
from . import workbook_fields
from ._cube import CubeError


class _Refusal(Exception):
    """Bad input the command names in one line instead of a traceback."""


def make_cube(args: argparse.Namespace) -> members_mod.BuilderCube:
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
        raise _Refusal(f"set {', '.join(missing)} (run through the cube-match runner)")
    return members_mod.BuilderCube(
        url, os.environ["CUBE_API_SECRET"], os.environ["CUBE_MATCH_EMAIL"]
    )


def _members(args: argparse.Namespace) -> int:
    """Write every Cube member to `--out` and print measures that share SQL."""
    out = Path(args.out).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    skipped: list[dict] = []
    try:
        cube = make_cube(args)
        found = members_mod.members(cube, skipped)
    except CubeError as exc:
        raise _Refusal(str(exc)) from exc
    for item in skipped:
        print(f"skipped {item['name']}: {item['reason']}", file=sys.stderr)
    out.write_text(
        json.dumps(
            {
                "members": [dataclasses.asdict(m) for m in found],
                "skipped": skipped,
                "cube_host": getattr(cube, "host", ""),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"{len(found)} members written to {out}")
    for group in members_mod.same_sql(found):
        print(f"same SQL: {', '.join(m.name for m in group)}")
    return 0


def _read_json(path: Path, what: str):
    if not path.is_file():
        raise _Refusal(f"{path}: no such {what} file")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise _Refusal(f"{path}: not JSON ({exc})") from exc


def _read_list(path: Path, what: str) -> list:
    data = _read_json(path, what)
    if not isinstance(data, list):
        raise _Refusal(f"{path}: expected a JSON list")
    return data


def _saved_members(path: Path) -> list[members_mod.Member]:
    try:
        data = _read_json(path, "members")
        return [members_mod.Member(**m) for m in data["members"]]
    except (_Refusal, TypeError, KeyError) as exc:
        raise _Refusal(
            f"{path}: unusable ({exc}); run `python -m scripts.cube_builder members` first"
        ) from exc


def _inventory_workbook(args: argparse.Namespace) -> int:
    """Print the fields a local `.twb` uses, as JSON."""
    path = Path(args.twb)
    if not path.is_file():
        raise _Refusal(f"{path}: no such workbook file")
    try:
        uses = workbook_fields.workbook_inventory(path.read_text(encoding="utf-8"))
    except (ParseError, UnicodeDecodeError, DefusedXmlException) as exc:
        raise _Refusal(
            f"{path}: not a workbook; a .twbx must be unzipped to its .twb ({exc})"
        ) from exc
    print(json.dumps([dataclasses.asdict(u) for u in uses], indent=2))
    return 0


def _inventory(args: argparse.Namespace) -> int:
    """Print a dashboard's fields from 3 sources as a markdown table, then JSON."""
    catalog = Path(args.catalog)
    if not catalog.is_file():
        raise _Refusal(f"{catalog}: no such catalog file")
    found = _saved_members(Path(args.members))
    try:
        uses = [
            workbook_fields.FieldUse(**{**u, "sheets": tuple(u["sheets"])})
            for u in _read_list(Path(args.review), "review")
        ]
        items = [
            {"field": a["field"], "status": a["status"]}
            for a in _read_list(Path(args.asana), "asana")
        ]
    except (TypeError, KeyError) as exc:
        raise _Refusal(f"unreadable input ({exc!r})") from exc
    catalog_found = inventory_mod.catalog_rows(
        catalog.read_text(encoding="utf-8"), args.slug
    )
    if not catalog_found:
        # Without its section every field would read as a disagreement.
        raise _Refusal(f"{catalog}: no section for {args.slug}; check the slug")
    rows = inventory_mod.inventory(
        catalog_found,
        uses,
        items,
        found,
    )
    print("| field | kind | member | sources | disagreement |")
    print("| --- | --- | --- | --- | --- |")
    for r in rows:
        cells = [r.field, r.kind, r.member, ", ".join(r.sources), r.disagreement]
        print("| " + " | ".join(c.replace("|", "\\|") for c in cells) + " |")
    print()
    print(json.dumps([dataclasses.asdict(r) for r in rows], indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run one command; exit code 2 means bad input, named on stderr."""
    parser = argparse.ArgumentParser(prog="cube_builder")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("members", help="list Cube's members and those sharing SQL")
    p.add_argument("--out", required=True)
    p.add_argument("--cube-url")
    p.set_defaults(fn=_members)

    p = sub.add_parser("inventory-workbook", help="list a workbook's fields, offline")
    p.add_argument("twb")
    p.set_defaults(fn=_inventory_workbook)

    p = sub.add_parser("inventory", help="join catalog, workbook and Asana, offline")
    p.add_argument("catalog")
    p.add_argument("slug")
    p.add_argument("--review", required=True)
    p.add_argument("--asana", required=True)
    p.add_argument("--members", required=True)
    p.set_defaults(fn=_inventory)

    args = parser.parse_args(argv)
    try:
        return args.fn(args)
    except _Refusal as exc:
        print(exc, file=sys.stderr)
        return 2
