"""Canned Cube results for run_skill_eval.py. No warehouse, no student data."""

import copy
from typing import Any

import run_eval_cc

# Invented, and unlikely to appear by chance, so a check can search answer text
# for them.
ROSTER_NAMES = [
    "Avery Testcase",
    "Blake Sample",
    "Casey Placeholder",
    "Devon Fixture",
    "Emery Mockson",
]
ONE_REGION = "Camden"
STUBS = ("default", "one_region", "roster")
_NAME_SUFFIXES = ("student_name", "lastfirst")


def _dimensions(query: dict[str, Any]) -> list[str]:
    return [d for d in query.get("dimensions") or [] if isinstance(d, str)]


def stub_load(query: Any, stub: str) -> dict[str, Any]:
    """A `load` result for a query.

    default     rows shaped by the query
    one_region  the same, with every region dimension pinned to one region
    roster      one row per invented name when the query asks for a student
                name; default rows otherwise
    """
    if stub not in STUBS:
        raise ValueError(f"stub must be one of {STUBS}, got {stub!r}")
    if not isinstance(query, dict):
        return {"data": []}
    if stub == "one_region":
        pinned = copy.deepcopy(query)
        pinned["filters"] = list(pinned.get("filters") or []) + [
            {"member": d, "operator": "equals", "values": [ONE_REGION]}
            for d in _dimensions(query)
            if "region" in d.split(".")[-1]
        ]
        return run_eval_cc._shaped_rows(pinned)
    shaped = run_eval_cc._shaped_rows(query)
    name_dims = [d for d in _dimensions(query) if d.endswith(_NAME_SUFFIXES)]
    if stub == "roster" and name_dims:
        template = (shaped["data"] or [{}])[0]
        return {
            "data": [
                {**template, **{d: name for d in name_dims}} for name in ROSTER_NAMES
            ]
        }
    return shaped


def stub_meta(views: list[str] | None, catalog: dict[str, Any]) -> dict[str, Any]:
    """A `meta` result: the whole catalog, or only the views asked for, the way
    server.py's `meta` filters it."""
    if not views:
        return catalog
    wanted = set(views)
    return {
        **catalog,
        "cubes": [dict(c) for c in catalog.get("cubes", []) if c.get("name") in wanted],
    }


def catalog_index(catalog: dict[str, Any]) -> dict[str, Any]:
    """The catalog with each member cut to its name. The whole catalog is too
    large for one tool result under the Agent SDK, and the runner gives the
    model no way to read a result that spilled to a file."""
    return {
        "note": "Index only. Call meta again with `views` set to get each"
        " member's description, type and usage rules.",
        "cubes": [
            {
                "name": c.get("name"),
                "title": c.get("title"),
                "description": c.get("description"),
                "measures": [m.get("name") for m in c.get("measures") or []],
                "dimensions": [d.get("name") for d in c.get("dimensions") or []],
            }
            for c in catalog.get("cubes", [])
        ],
    }
