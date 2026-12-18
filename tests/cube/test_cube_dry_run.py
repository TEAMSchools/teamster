"""Dry-run every Cube multi-stage measure in BigQuery. Local only: no workflow
runs this file, because it needs the developer's own Google Cloud login.

Run before pushing a Cube model change, and with --cube-marts-dataset after a
dev build of a dbt change that a Cube mart depends on (name the rebuilt marts
with --cube-marts-tables).
"""

import functools
import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import google.auth
import google.auth.exceptions
import pytest
import yaml
from google.api_core.exceptions import GoogleAPIError
from google.cloud import bigquery

REPO_ROOT = Path(__file__).resolve().parents[2]
CUBE_DIR = REPO_ROOT / "src" / "cube"
HELPER_REF = re.compile(r"\{(_\w+)\}")
MARTS_REF = re.compile(r"\bkipptaf_marts\.(\w+)")
PROJECT = "teamster-332318"
LOGIN_FIX = "run `gcloud auth application-default login`, then rerun"
NODE_FIX = "Cube packages missing: run `npm ci --prefix src/cube`"


@dataclass(frozen=True)
class Case:
    view: str
    measure: str  # view-qualified
    variant: str  # alone | with_count | with_count_iep
    query: dict


@functools.cache
def _compiled_views() -> dict[str, dict[str, set[str]]]:
    """View name -> {"measures": names, "dimensions": names}, from /meta."""
    assert (CUBE_DIR / "node_modules" / "@cubejs-backend").is_dir(), NODE_FIX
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
    excluded = [
        d for m in [measure, *helpers] for d in m.get("grain", {}).get("exclude", [])
    ]
    for d in excluded:
        parts = d.split(".")
        # A `prefix: true` join surfaces `<join>_<member>`; try that first.
        candidates = [f"{view}.{parts[-2]}_{parts[-1]}"] if len(parts) > 1 else []
        for name in [*candidates, f"{view}.{parts[-1]}"]:
            if name in dims:
                return [name]
    if excluded:
        pytest.fail(f"{view} exposes none of {excluded}; the share has no grouping")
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
    assert (CUBE_DIR / "node_modules" / "@cubejs-backend").is_dir(), NODE_FIX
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


def rewrite_marts(sql: str, dataset: str, existing: set[str]) -> str:
    """Point kipptaf_marts.<table> at dataset, only for tables it holds."""
    return MARTS_REF.sub(
        lambda m: f"{dataset}.{m[1]}" if m[1] in existing else m[0], sql
    )


def make_bq_client() -> bigquery.Client:
    try:
        credentials, _ = google.auth.default()
    except google.auth.exceptions.DefaultCredentialsError as e:
        pytest.fail(f"No Google Cloud login ({e}): {LOGIN_FIX}")
    return bigquery.Client(project=PROJECT, credentials=credentials)


def _rows(client: bigquery.Client, sql: str) -> list:
    try:
        return list(client.query(sql).result())
    except google.auth.exceptions.RefreshError as e:
        pytest.fail(f"Google Cloud login expired ({e}): {LOGIN_FIX}")


def named_marts(dataset: str, tables: str) -> set[str]:
    """Marts to read from dataset. Only the marts you rebuilt: older dev copies
    of other marts (often views where prod has tables) fail planning alone."""
    named = {t for t in tables.split(",") if t}
    if dataset == "kipptaf_marts" and named:
        pytest.fail("--cube-marts-tables needs --cube-marts-dataset <dev dataset>")
    if dataset != "kipptaf_marts" and not named:
        pytest.fail("--cube-marts-dataset needs --cube-marts-tables <mart,...>")
    return named


@pytest.fixture(scope="session")
def bq_client() -> bigquery.Client:
    return make_bq_client()


@pytest.fixture(scope="session")
def dry_run_env(bq_client, request) -> dict:
    """Current year, a security context that reaches every row, and the
    marts dataset to read with the tables it holds."""
    dataset = request.config.getoption("--cube-marts-dataset")
    year = _rows(
        bq_client,
        "select distinct academic_year from kipptaf_marts.dim_dates"
        " where is_current_academic_year",
    )
    abbreviations = _rows(
        bq_client, "select distinct abbreviation from kipptaf_marts.dim_locations"
    )
    named = named_marts(dataset, request.config.getoption("--cube-marts-tables"))
    existing = set()
    if named:
        held = {
            r.table_name
            for r in _rows(
                bq_client,
                f"select table_name from `{PROJECT}.{dataset}`.INFORMATION_SCHEMA.TABLES",
            )
        }
        assert named <= held, f"not built in {dataset}: {sorted(named - held)}"
        existing = named
    return {
        "year": year[0].academic_year,
        "context": {
            "groups": ["student"],
            "allowed_student_abbreviations": [r.abbreviation for r in abbreviations],
        },
        "dataset": dataset,
        "existing": existing,
    }


def _with_year(query: dict, year: int) -> dict:
    filters = [
        {**f, "values": [str(year)]} if f["member"].endswith(".academic_year") else f
        for f in query["filters"]
    ]
    return {**query, "filters": filters}


# Cases are enumerated offline with a placeholder year; the test swaps in the
# warehouse's current year, so collection needs no Google Cloud login. A
# failure here is reported by test_cases_collect, not as a collection error
# that would stop every other file in tests/cube/.
try:
    CASES, CASES_ERROR = build_cases(current_year=0), None
except (AssertionError, pytest.fail.Exception, subprocess.SubprocessError) as e:
    CASES, CASES_ERROR = [], str(e)


def test_cases_collect():
    assert CASES_ERROR is None, CASES_ERROR


@pytest.mark.parametrize(
    "case", CASES, ids=[f"{c.view}:{c.measure}:{c.variant}" for c in CASES]
)
def test_multi_stage_plans(case, bq_client, dry_run_env):
    sql = compile_sql(
        _with_year(case.query, dry_run_env["year"]), dry_run_env["context"]
    )
    assert "1 = 0" not in sql, f"{case.view}: access policy denied the test context"
    sql = rewrite_marts(sql, dry_run_env["dataset"], dry_run_env["existing"])
    config = bigquery.QueryJobConfig(dry_run=True, use_query_cache=False)
    try:
        bq_client.query(sql, job_config=config)
    except google.auth.exceptions.RefreshError as e:
        pytest.fail(f"Google Cloud login expired ({e}): {LOGIN_FIX}")
    except GoogleAPIError as err:
        pytest.fail(f"{case.view}:{case.measure}:{case.variant} failed to plan: {err}")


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
    assert "'TEAM'" in sql  # params inlined


STAFF_DATES_CONTEXTS = {
    "staff_directory": {"groups": ["staff-directory"]},
    "staff_pii": {
        "groups": ["staff-pii-all_in_scope"],
        "allowed_abbreviations": ["TEAM"],
        "allowed_department_groups": ["Teaching"],
    },
}


@pytest.mark.parametrize("view", sorted(STAFF_DATES_CONTEXTS))
def test_staff_work_history_dates_are_bounded(view):
    # BigQuery does not push an ON-clause bound into a LEFT range join, so the
    # dates input itself must be bounded or every query scans dim_dates to 9999.
    dims = sorted(d for d in _compiled_views()[view]["dimensions"] if ".dates_" in d)
    assert dims, f"{view} exposes no dates_* members"
    query = {
        "dimensions": dims,
        "filters": [
            {
                "member": f"{view}.dates_academic_year",
                "operator": "equals",
                "values": ["2025"],
            }
        ],
        "timezone": "America/New_York",
        "limit": 1,
    }
    if view == "staff_directory":
        query["measures"] = ["staff_directory.count_employees"]
    sql = compile_sql(query, STAFF_DATES_CONTEXTS[view])
    assert "1 = 0" not in sql, f"{view}: access policy denied the test context"
    joined = sql.split("AS `staff_work_history_dates`", 1)
    assert len(joined) == 2, sql
    # The bound sits in the dates subquery, before the join alias; no floor.
    assert "INTERVAL 2 YEAR" in joined[0]
    assert "2021-01-01" not in sql
    on = re.search(r"\bON\b(.*?)(?:LEFT JOIN|WHERE|$)", joined[1], re.S)
    assert on, sql
    assert "INTERVAL" not in on[1]
    assert (
        "`staff_work_history_dates`.date_key BETWEEN"
        " `staff_work_history`.effective_start_date"
    ) in on[1]
    assert "date_day" not in on[1]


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


def test_rewrite_only_existing_tables():
    sql = "FROM kipptaf_marts.dim_a AS a JOIN kipptaf_marts.dim_b AS b"
    out = rewrite_marts(sql, "zz_x_kipptaf_marts", {"dim_a"})
    assert out == "FROM zz_x_kipptaf_marts.dim_a AS a JOIN kipptaf_marts.dim_b AS b"


def test_rewrite_default_is_noop():
    sql = "FROM kipptaf_marts.dim_a"
    assert rewrite_marts(sql, "kipptaf_marts", set()) == sql


def test_bigquery_client_fails_clearly(monkeypatch):
    def boom(*a, **k):
        raise google.auth.exceptions.DefaultCredentialsError("no adc")

    monkeypatch.setattr(google.auth, "default", boom)
    with pytest.raises(
        pytest.fail.Exception, match="gcloud auth application-default login"
    ):
        make_bq_client()


def test_group_dim_resolves_prefixed_join_member():
    measure = {"sql": "x", "grain": {"exclude": ["locations.abbreviation"]}}
    dims = {"v.locations_abbreviation"}
    assert _group_dim(measure, {}, "v", dims) == ["v.locations_abbreviation"]


def test_group_dim_fails_when_view_exposes_no_excluded_dim():
    measure = {"sql": "x", "grain": {"exclude": ["mastery_level"]}}
    with pytest.raises(pytest.fail.Exception, match="mastery_level"):
        _group_dim(measure, {}, "v", set())


def test_tables_without_dataset_fail():
    with pytest.raises(pytest.fail.Exception, match="--cube-marts-dataset"):
        named_marts("kipptaf_marts", "dim_a")


def test_dataset_without_tables_fails():
    with pytest.raises(pytest.fail.Exception, match="--cube-marts-tables"):
        named_marts("zz_x_kipptaf_marts", "")
