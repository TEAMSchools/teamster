"""Dry-run every Cube multi-stage measure in BigQuery. Local only: no workflow
runs this file, because it needs the developer's own Google Cloud login.

Run before pushing a Cube model change, and with --cube-marts-dataset after a
dev build of a dbt change that a Cube mart depends on.
"""

import functools
import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CUBE_DIR = REPO_ROOT / "src" / "cube"
HELPER_REF = re.compile(r"\{(_\w+)\}")


@dataclass(frozen=True)
class Case:
    view: str
    measure: str  # view-qualified
    variant: str  # alone | with_count | with_count_iep
    query: dict


@functools.cache
def _compiled_views() -> dict[str, dict[str, set[str]]]:
    """View name -> {"measures": names, "dimensions": names}, from /meta."""
    proc = subprocess.run(
        ["node", "compile-meta.js", "model"],
        cwd=CUBE_DIR,
        capture_output=True,
        text=True,
        timeout=180,
        check=True,
    )
    meta = json.loads(proc.stdout.strip().splitlines()[-1])
    return {
        v["name"]: {
            "measures": {m["name"] for m in v["measures"]},
            "dimensions": {d["name"] for d in v["dimensions"]},
        }
        for v in meta["cubes"]
    }


def view_member_names() -> set[str]:
    views = _compiled_views().values()
    return {n for v in views for kind in ("measures", "dimensions") for n in v[kind]}


def _multi_stage_measures() -> list[tuple[dict, dict]]:
    """(measure, {name: measure} of its cube) for public multi-stage measures."""
    out = []
    for f in sorted((CUBE_DIR / "model" / "cubes").rglob("*.yml")):
        for cube in (yaml.safe_load(f.read_text()) or {}).get("cubes", []):
            by_name = {m["name"]: m for m in cube.get("measures", [])}
            out += [
                (m, by_name)
                for m in by_name.values()
                if m.get("multi_stage") and m.get("public")
            ]
    return out


def _group_dim(measure: dict, by_name: dict, view: str, dims: set[str]) -> list[str]:
    """The first dimension the measure's helpers drop from the grain that the
    view exposes; a share is read grouped by one of them."""
    helpers = [by_name[h] for h in HELPER_REF.findall(measure["sql"]) if h in by_name]
    for m in [measure, *helpers]:
        for d in m.get("grain", {}).get("exclude", []):
            name = f"{view}.{d.split('.')[-1]}"
            if name in dims:
                return [name]
    return []


def build_cases(current_year: int) -> list[Case]:
    cases = []
    for measure, by_name in _multi_stage_measures():
        for view, members in sorted(_compiled_views().items()):
            qualified = f"{view}.{measure['name']}"
            if qualified not in members["measures"]:
                continue
            dims = members["dimensions"]
            group = _group_dim(measure, by_name, view, dims)
            filters = [
                {
                    "member": f"{view}.academic_year",
                    "operator": "equals",
                    "values": [str(current_year)],
                }
            ]
            if f"{view}.response_type" in dims:
                filters.append(
                    {
                        "member": f"{view}.response_type",
                        "operator": "equals",
                        "values": ["overall"],
                    }
                )
            count = f"{view}.count_students"
            iep = f"{view}.is_iep"
            variants = {"alone": ([qualified], group)}
            if count in members["measures"]:
                variants["with_count"] = ([qualified, count], group)
                if iep in dims:
                    variants["with_count_iep"] = ([qualified, count], [*group, iep])
            cases += [
                Case(
                    view,
                    qualified,
                    v,
                    {"measures": ms, "dimensions": ds, "filters": filters},
                )
                for v, (ms, ds) in variants.items()
            ]
    return cases


def compile_sql(query: dict, security_context: dict) -> str:
    """BigQuery SQL Cube's /sql would produce for query, params inlined."""
    assert (CUBE_DIR / "node_modules" / "@cubejs-backend").is_dir(), (
        "Cube packages missing: run `npm ci --prefix src/cube`"
    )
    proc = subprocess.run(
        ["node", "compile-sql.js", "model"],
        cwd=CUBE_DIR,
        input=json.dumps({"query": query, "securityContext": security_context}),
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.returncode == 0, proc.stderr.strip()
    # Cube prints a Cube Store warning on stdout first; the JSON is the last line.
    return json.loads(proc.stdout.strip().splitlines()[-1])["sql"]


def test_compile_sql_reaches_rows():
    ctx = {"groups": ["student"], "allowed_student_abbreviations": ["TEAM", "Rise"]}
    sql = compile_sql(
        {
            "measures": [
                "student_assessment_scores_view.pct_students_at_level",
                "student_assessment_scores_view.count_students",
            ],
            "dimensions": ["student_assessment_scores_view.mastery_level"],
        },
        ctx,
    )
    assert "1 = 0" not in sql
    assert "kipptaf_marts.dim_student_enrollments" in sql
    assert "'TEAM'" in sql and "cte_4" in sql  # params inlined; 5 CTEs


def test_cases_cover_every_public_multi_stage_measure():
    measures = {c.measure.split(".")[1] for c in build_cases(current_year=2025)}
    assert {
        "pct_students_at_level",
        "pct_students_by_iready_placement",
        "pct_students_by_growth_since_first_period",
        "pct_students_by_growth_since_second_period",
        "sum_region_students_needed",
    } <= measures


def test_share_gets_three_variants():
    cases = [
        c
        for c in build_cases(2025)
        if c.measure == "student_assessment_scores_view.pct_students_at_level"
    ]
    assert {c.variant for c in cases} == {"alone", "with_count", "with_count_iep"}
    iep = next(c for c in cases if c.variant == "with_count_iep")
    assert "student_assessment_scores_view.mastery_level" in iep.query["dimensions"]
    assert "student_assessment_scores_view.is_iep" in iep.query["dimensions"]


def test_goals_measure_gets_alone_only():
    cases = [
        c
        for c in build_cases(2025)
        if c.measure.endswith(".sum_region_students_needed")
    ]
    assert {c.variant for c in cases} == {"alone"}


def test_group_dims_resolve_to_view_members():
    names = view_member_names()
    for c in build_cases(2025):
        for d in c.query["dimensions"]:
            assert d in names, d
