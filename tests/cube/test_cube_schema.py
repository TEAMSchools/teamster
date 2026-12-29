"""Cube schema invariants — cube/view names carry no warehouse prefix."""

import functools
import json
import pathlib
import re
import shutil
import subprocess

import pytest
import yaml

CUBE_MODEL_DIR = pathlib.Path(__file__).parents[2] / "src" / "cube" / "model"
ACCESS_JS = CUBE_MODEL_DIR.parent / "access.js"


def _names() -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for path in CUBE_MODEL_DIR.rglob("*.yml"):
        doc = yaml.safe_load(path.read_text()) or {}
        for kind in ("cubes", "views"):
            for obj in doc.get(kind, []) or []:
                found.append((str(path), obj["name"]))
    return found


def test_no_dim_or_fct_prefix_on_cube_names() -> None:
    offenders = [
        f"{path}: {name}"
        for path, name in _names()
        if name.startswith(("dim_", "fct_"))
    ]
    assert not offenders, (
        "cube/view names must not carry a dim_/fct_ prefix:\n" + "\n".join(offenders)
    )


def test_model_dir_has_cubes() -> None:
    # Guard against a path regression silently passing the prefix test.
    assert _names(), f"no cubes/views found under {CUBE_MODEL_DIR}"


def _access_policy_groups() -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for path in CUBE_MODEL_DIR.rglob("*.yml"):
        doc = yaml.safe_load(path.read_text()) or {}
        for obj in doc.get("views", []) or []:
            for policy in obj.get("access_policy", []) or []:
                group = policy.get("group")
                if group is not None:
                    found.append((str(path), group))
    return found


def test_no_retired_cube_access_group_prefix() -> None:
    # The access_policy pivot retired the cube-access-* group names in favor of
    # student-*/staff-* scope groups; guard against a regression back to them.
    offenders = [
        f"{path}: {group}"
        for path, group in _access_policy_groups()
        if group.startswith("cube-access-")
    ]
    assert not offenders, (
        "access_policy groups must not use the retired cube-access- prefix:\n"
        + "\n".join(offenders)
    )


def test_views_declare_access_policies() -> None:
    # RLS lives entirely in access_policy now; a view losing its policy block
    # would silently default-open. Guard against the group set going empty.
    assert _access_policy_groups(), "no access_policy groups found under views"


def _pre_aggregations_by_root_cube() -> dict[str, list[dict]]:
    # Keyed by the fact cube the pre-aggregation is declared on.
    found: dict[str, list[dict]] = {}
    for path in CUBE_MODEL_DIR.rglob("cubes/**/*.yml"):
        doc = yaml.safe_load(path.read_text()) or {}
        for cube in doc.get("cubes", []) or []:
            pre_aggs = cube.get("pre_aggregations", []) or []
            if pre_aggs:
                found[cube["name"]] = pre_aggs
    return found


def _filter_members(filters: list[dict]) -> list[str]:
    # row_level filters can nest boolean combinators (Cube's accessPolicy
    # schema) — walk "or"/"and" branches too, not just the top-level list.
    members = []
    for f in filters:
        if "member" in f:
            members.append(f["member"])
        for combinator in ("or", "and"):
            if combinator in f:
                members.extend(_filter_members(f[combinator]))
    return members


def _include_name(include: str | dict) -> str:
    # An includes entry is a member name, or an object ({name, meta, ...})
    # when the view overrides that member's meta.
    return include["name"] if isinstance(include, dict) else include


def _view_member_to_qualified_name(view_doc: dict) -> dict[str, str]:
    # Maps each member name exposed by this view back to its cube-qualified
    # name, honoring each includes block's prefix: setting (see
    # src/cube/CLAUDE.md "row_level.filters[].member is a flat view-member
    # name" -- prefix: true -> "<lastJoinPathSegment>_<member>", else bare).
    mapping: dict[str, str] = {}
    for cube_ref in view_doc.get("cubes", []) or []:
        join_cube = cube_ref["join_path"].split(".")[-1]
        prefixed = cube_ref.get("prefix", False)
        for member in map(_include_name, cube_ref.get("includes", []) or []):
            exposed = f"{join_cube}_{member}" if prefixed else member
            mapping[exposed] = f"{join_cube}.{member}"
    return mapping


def _view_exposed_members(view_doc: dict) -> set[str]:
    # Reconstructs the flat member names a view actually exposes, the same
    # way Cube does: prefix: true -> "<lastJoinPathSegment>_<member>",
    # else bare (see src/cube/CLAUDE.md "row_level.filters[].member is a
    # flat view-member name, not a cube-qualified path").
    exposed: set[str] = set()
    for cube_ref in view_doc.get("cubes", []) or []:
        join_cube = cube_ref["join_path"].split(".")[-1]
        prefixed = cube_ref.get("prefix", False)
        for member in map(_include_name, cube_ref.get("includes", []) or []):
            exposed.add(f"{join_cube}_{member}" if prefixed else member)
    return exposed


def _root_cube(view_doc: dict) -> str | None:
    cube_refs = view_doc.get("cubes", []) or []
    if not cube_refs:
        return None
    return cube_refs[0]["join_path"].split(".")[0]


def test_pre_aggregation_covers_row_level_scoping_members() -> None:
    # A row_level scoping member added to a view's access_policy without a
    # matching addition to that fact's pre-aggregation dimensions silently
    # drops scoped viewers back to the slow fact-scan path -- no error, no
    # test failure otherwise.
    pre_aggs_by_cube = _pre_aggregations_by_root_cube()
    offenders = []
    for path in CUBE_MODEL_DIR.rglob("views/**/*.yml"):
        doc = yaml.safe_load(path.read_text()) or {}
        for view in doc.get("views", []) or []:
            root = _root_cube(view)
            if root not in pre_aggs_by_cube:
                continue

            member_map = _view_member_to_qualified_name(view)
            filter_members = [
                member
                for policy in view.get("access_policy", []) or []
                for member in _filter_members(
                    policy.get("row_level", {}).get("filters", []) or []
                )
            ]

            for pre_agg in pre_aggs_by_cube[root]:
                rollup_dims = set(pre_agg.get("dimensions", []) or [])
                for filter_member in filter_members:
                    qualified = member_map.get(filter_member)
                    if qualified is not None and qualified not in rollup_dims:
                        offenders.append(
                            f"{path}: view {view['name']!r} row_level member "
                            f"{filter_member!r} ({qualified}) is not in "
                            f"{root}.{pre_agg['name']}'s dimensions"
                        )
    assert not offenders, (
        "pre-aggregation missing a dimension its own view scopes row_level on:\n"
        + "\n".join(offenders)
    )


def test_coarse_grain_pre_aggregations_require_aligned_date_ranges() -> None:
    # Cube defaults allow_non_strict_date_range_match to true for any rollup
    # with a time_dimension. Above day grain that lets the rollup serve a date
    # range that does not align with its buckets, and it returns wrong rows
    # with no error (#5744: 0 rows for Sep-Oct from a year-grain rollup).
    offenders = [
        f"{cube}.{pre_agg['name']}"
        for cube, pre_aggs in _pre_aggregations_by_root_cube().items()
        for pre_agg in pre_aggs
        if pre_agg.get("time_dimension")
        and pre_agg.get("granularity", "day") != "day"
        and pre_agg.get("allow_non_strict_date_range_match") is not False
    ]
    assert not offenders, (
        "set allow_non_strict_date_range_match: false on these rollups:\n"
        + "\n".join(offenders)
    )


def test_refresh_key_sql_names_its_cubes_table() -> None:
    # A refresh_key sql that reads table metadata repeats the cube's table name
    # as a string. Rename the table and update sql_table but not that string,
    # and the metadata query returns no rows, its value never changes, and the
    # rollup silently stops refreshing.
    offenders = []
    for path in CUBE_MODEL_DIR.rglob("cubes/**/*.yml"):
        doc = yaml.safe_load(path.read_text()) or {}
        for cube in doc.get("cubes", []) or []:
            table = (cube.get("sql_table") or "").split(".")[-1]
            for pre_agg in cube.get("pre_aggregations", []) or []:
                sql = (pre_agg.get("refresh_key") or {}).get("sql")
                if sql and table not in sql:
                    offenders.append(f"{path}: {cube['name']}.{pre_agg['name']}")
    assert not offenders, (
        "refresh_key sql does not name its cube's sql_table:\n" + "\n".join(offenders)
    )


def test_refresh_key_window_ends_at_build_range_end() -> None:
    # A refresh_key that limits rebuilds to a date window must end that window at
    # build_range_end. If the window ends earlier, a partition past it reads
    # 'frozen' forever and stops picking up new rows, with no error.
    offenders = []
    for path in CUBE_MODEL_DIR.rglob("cubes/**/*.yml"):
        doc = yaml.safe_load(path.read_text()) or {}
        for cube in doc.get("cubes", []) or []:
            for pre_agg in cube.get("pre_aggregations", []) or []:
                key_sql = (pre_agg.get("refresh_key") or {}).get("sql") or ""
                end_sql = (pre_agg.get("build_range_end") or {}).get("sql") or ""
                if "GENERATE_DATE_ARRAY" not in key_sql or not end_sql:
                    continue
                ceiling = re.sub(r"\s+", "", re.sub(r"^\s*SELECT", "", end_sql))
                if ceiling not in re.sub(r"\s+", "", key_sql):
                    offenders.append(f"{path}: {cube['name']}.{pre_agg['name']}")
    assert not offenders, (
        "refresh_key window does not end at build_range_end:\n" + "\n".join(offenders)
    )


def test_row_level_filter_members_are_exposed_by_their_view() -> None:
    # A row_level filter naming a member the view doesn't (or no longer)
    # expose compiles fine but silently never matches -- Cube has no
    # standalone error for it (this is the same prefix/bare divergence
    # documented in src/cube/CLAUDE.md).
    offenders = []
    for path in CUBE_MODEL_DIR.rglob("views/**/*.yml"):
        doc = yaml.safe_load(path.read_text()) or {}
        for view in doc.get("views", []) or []:
            exposed = _view_exposed_members(view)
            for policy in view.get("access_policy", []) or []:
                filters = policy.get("row_level", {}).get("filters", []) or []
                for member in _filter_members(filters):
                    if member not in exposed:
                        offenders.append(
                            f"{path}: view {view['name']!r} group "
                            f"{policy.get('group')!r} row_level member "
                            f"{member!r} is not exposed by this view"
                        )
    assert not offenders, (
        "row_level filter references a member the view doesn't expose:\n"
        + "\n".join(offenders)
    )


REPO_ROOT = pathlib.Path(__file__).parents[2]
DBT_MODELS_DIR = REPO_ROOT / "src" / "dbt" / "kipptaf" / "models"
AI_CONTEXT_MAX = 2000

# (cube, member) -> (dbt model, column). A Cube member that reads one column
# directly carries the same description as that column in dbt.
TWINS: dict[tuple[str, str], tuple[str, str]] = {
    ("student_attendance_enrollment_daily", "is_enrolled"): (
        "fct_student_attendance_enrollment_daily",
        "is_enrolled",
    ),
    ("student_school_enrollments", "last_enrolled_date"): (
        "dim_student_enrollments",
        "last_enrolled_date_key",
    ),
    ("student_section_enrollments", "last_enrolled_date"): (
        "dim_student_section_enrollments",
        "last_enrolled_date",
    ),
}

# "<cube>.<member>" or "<view>" -> phrases that must appear in that member's
# description or ai_context (case-insensitive, whitespace-collapsed), so a later
# edit cannot drop a moved fact silently.
PHRASES: dict[str, list[str]] = {}


def _norm(text: str | None) -> str:
    return " ".join((text or "").split())


def _cube_docs() -> dict[str, dict]:
    docs: dict[str, dict] = {}
    for path in (CUBE_MODEL_DIR / "cubes").rglob("*.yml"):
        doc = yaml.safe_load(path.read_text()) or {}
        for cube in doc.get("cubes", []):
            docs[cube["name"]] = cube
    return docs


def _view_docs() -> dict[str, dict]:
    docs: dict[str, dict] = {}
    for path in (CUBE_MODEL_DIR / "views").rglob("*.yml"):
        doc = yaml.safe_load(path.read_text()) or {}
        for view in doc.get("views", []):
            docs[view["name"]] = view
    return docs


def _members(cube: dict) -> dict[str, dict]:
    return {m["name"]: m for m in cube.get("dimensions", []) + cube.get("measures", [])}


def _resolve_member(cubes: dict[str, dict], cube_name: str, member: str) -> dict | None:
    """Find a member on a cube, following `extends` (staff_lead_teacher)."""
    cube = cubes.get(cube_name)
    while cube is not None:
        found = _members(cube).get(member)
        if found is not None:
            return found
        parent = cube.get("extends")
        cube = cubes.get(parent) if parent else None
    return None


@functools.cache
def _dbt_columns() -> dict[tuple[str, str], dict]:
    index: dict[tuple[str, str], dict] = {}
    for path in DBT_MODELS_DIR.rglob("*.yml"):
        doc = yaml.safe_load(path.read_text()) or {}
        for m in doc.get("models", []) or []:
            for c in m.get("columns", []) or []:
                index[(m["name"], c["name"])] = c
    return index


def _dbt_column(model: str, column: str) -> dict:
    found = _dbt_columns().get((model, column))
    assert found is not None, f"dbt column {model}.{column} not found"
    return found


def _view_override_texts(view: dict) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for block in view.get("cubes", []):
        for inc in block.get("includes", []) or []:
            if isinstance(inc, dict):
                text = (inc.get("meta") or {}).get("ai_context")
                if text:
                    out.append((inc["name"], text))
    return out


def _ai_contexts() -> list[tuple[str, str]]:
    """Every ai_context in the model: cube members, views, view overrides."""
    out: list[tuple[str, str]] = []
    for name, cube in _cube_docs().items():
        for m in _members(cube).values():
            text = (m.get("meta") or {}).get("ai_context")
            if text:
                out.append((f"{name}.{m['name']}", text))
    for name, view in _view_docs().items():
        text = (view.get("meta") or {}).get("ai_context")
        if text:
            out.append((name, text))
        out += [(f"{name}:{member}", t) for member, t in _view_override_texts(view)]
    return out


def test_moved_facts_keep_their_key_phrases() -> None:
    cubes, views = _cube_docs(), _view_docs()
    missing: list[str] = []
    for key, phrases in PHRASES.items():
        if key in views:
            view = views[key]
            parts = [
                view.get("description"),
                (view.get("meta") or {}).get("ai_context"),
            ]
            parts += [t for _, t in _view_override_texts(view)]
        else:
            cube_name, member_name = key.split(".", 1)
            member = _resolve_member(cubes, cube_name, member_name)
            assert member is not None, f"{key}: member not found"
            parts = [
                member.get("description"),
                (member.get("meta") or {}).get("ai_context"),
            ]
        text = " ".join(_norm(p) for p in parts).lower()
        missing += [f"{key}: {p!r}" for p in phrases if _norm(p).lower() not in text]
    assert not missing, "moved facts missing:\n" + "\n".join(missing)


# A time member reads its date column through CAST(... AS TIMESTAMP).
_ONE_COLUMN = re.compile(
    r"^\s*(?:CAST\(\s*)?(?:\{CUBE\}\.)?`?(\w+)`?(?:\s+AS\s+TIMESTAMP\s*\))?\s*$",
    re.IGNORECASE,
)


def test_twinned_members_match_their_dbt_description() -> None:
    cubes = _cube_docs()
    mismatches: list[str] = []
    for (cube_name, member_name), (model, column) in TWINS.items():
        member = _members(cubes[cube_name])[member_name]
        read = _ONE_COLUMN.match(str(member.get("sql", "")))
        assert read and read.group(1) == column, (
            f"{cube_name}.{member_name} does not read {column} directly"
        )
        cube_text = _norm(member.get("description"))
        dbt_text = _norm(_dbt_column(model, column).get("description"))
        if cube_text != dbt_text:
            mismatches.append(
                f"{cube_name}.{member_name} vs {model}.{column}:\n"
                f"  cube: {cube_text}\n  dbt:  {dbt_text}"
            )
    assert not mismatches, "\n".join(mismatches)


def test_ai_context_fits_the_cap() -> None:
    too_long = [
        f"{key}: {len(text)} chars"
        for key, text in _ai_contexts()
        if len(text) > AI_CONTEXT_MAX
    ]
    assert not too_long, (
        f"ai_context over {AI_CONTEXT_MAX} chars (Cube truncates silently):\n"
        + "\n".join(too_long)
    )


def test_view_overrides_do_not_hide_cube_ai_context() -> None:
    """An include-level override replaces the member's whole meta in that view,
    so it must restate any ai_context the cube member already carries."""
    cubes = _cube_docs()
    hidden: list[str] = []
    for view_name, view in _view_docs().items():
        for block in view.get("cubes", []):
            cube_name = str(block["join_path"]).split(".")[-1].strip()
            for inc in block.get("includes", []) or []:
                if not isinstance(inc, dict) or "meta" not in inc:
                    continue
                member = _resolve_member(cubes, cube_name, inc["name"])
                assert member is not None, (
                    f"{view_name}: override on {cube_name}.{inc['name']} "
                    "matches no member"
                )
                base = _norm((member.get("meta") or {}).get("ai_context"))
                override = _norm((inc.get("meta") or {}).get("ai_context"))
                if base and base not in override:
                    hidden.append(f"{view_name}: {cube_name}.{inc['name']}")
    assert not hidden, "overrides hide a cube-level ai_context:\n" + "\n".join(hidden)


def _exposed_name(block: dict, member: str) -> str:
    if block.get("prefix"):
        return f"{str(block['join_path']).split('.')[-1].strip()}_{member}"
    return member


def test_grade_band_points_to_grade_level_only_where_it_exists() -> None:
    """locations is shared with staff_directory, which has no grade_level, so
    the pointer lives in per-view overrides, not on the cube member."""
    cubes = _cube_docs()
    base = _norm(
        (_members(cubes["locations"])["grade_band"].get("meta") or {}).get("ai_context")
    )
    wrong: list[str] = []
    for view_name, view in _view_docs().items():
        names = {_include_name(i) for b in view.get("cubes", []) for i in b["includes"]}
        for block in view.get("cubes", []):
            if not str(block["join_path"]).strip().endswith("locations"):
                continue
            for inc in block["includes"]:
                if _include_name(inc) != "grade_band":
                    continue
                text = base
                if isinstance(inc, dict) and "meta" in inc:
                    text = _norm(inc["meta"].get("ai_context"))
                if ("grade_level" in names) != ("use grade_level" in text):
                    wrong.append(view_name)
    assert not wrong, "grade_band pointer to grade_level is wrong in: " + ", ".join(
        wrong
    )


_COMPILER = (
    REPO_ROOT / "src" / "cube" / "node_modules" / "@cubejs-backend" / "schema-compiler"
)


_NEEDS_CUBE = pytest.mark.skipif(
    not _COMPILER.exists() or shutil.which("node") is None,
    reason="Cube node_modules not installed (npm ci in src/cube)",
)


@functools.cache
def _compile_model() -> subprocess.CompletedProcess:
    # One compile per session; the tests below share it.
    return subprocess.run(
        [
            "node",
            str(REPO_ROOT / "src" / "cube" / "compile-meta.js"),
            str(CUBE_MODEL_DIR),
        ],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )


@_NEEDS_CUBE
def test_model_compiles_with_cube() -> None:
    out = _compile_model()
    assert out.returncode == 0, out.stderr[-2000:]
    compiled = {c["name"]: c for c in json.loads(out.stdout)["cubes"]}
    assert "student_assessment_scores_view" in compiled

    # Every YAML override must land on its member as aiContext, the key REST
    # /meta serves overrides under.
    misplaced: list[str] = []
    for view_name, view in _view_docs().items():
        members = {
            m["name"]: m
            for m in compiled[view_name]["dimensions"] + compiled[view_name]["measures"]
        }
        for block in view.get("cubes", []):
            for inc in block.get("includes", []) or []:
                if not isinstance(inc, dict) or "meta" not in inc:
                    continue
                name = f"{view_name}.{_exposed_name(block, inc['name'])}"
                got = (members.get(name, {}).get("meta") or {}).get("aiContext")
                if _norm(got) != _norm(inc["meta"].get("ai_context")):
                    misplaced.append(name)
    assert not misplaced, "overrides not served as aiContext:\n" + "\n".join(misplaced)


# Dimensions the DDI Suite workbook's sheets read, which Cube must serve on the
# assessment-scores view (spec: 2026-11-11-ddi-suite-student-dimensions).
DDI_SUITE_VIEW_MEMBERS = [
    "school_week_start_date",
    "school_week_end_date",
    "is_sipps",
    "is_tutoring",
    "is_self_contained",
    "homeroom_name",
    "homeroom_section_number",
    "is_low_25",
    "state_test_proficiency",
    "dibels_most_recent_composite",
]

# Each subject-matched flag on the scores cube: the column it reads from
# fct_student_subject_status_annual through the student_subjects_annual join.
DDI_SUITE_SUBJECT_FLAGS = {
    "is_low_25": "is_prior_year_low_25",
    "state_test_proficiency": "prior_year_state_test_proficiency",
    "bucket": "bucket",
}


def test_subject_flags_read_the_subject_matched_join() -> None:
    cubes = _cube_docs()
    scores = {d["name"]: d for d in cubes["student_assessment_scores"]["dimensions"]}
    problems = [
        f"{member}: does not read student_subjects_annual.{col}"
        for member, col in DDI_SUITE_SUBJECT_FLAGS.items()
        if _norm(scores.get(member, {}).get("sql"))
        != f"{{student_subjects_annual.{col}}}"
    ]
    assert not problems, "\n".join(problems)


def test_subject_status_joins_match_one_row() -> None:
    cubes = _cube_docs()
    scores = {j["name"]: j for j in cubes["student_assessment_scores"]["joins"]}
    sql = _norm(scores["student_subjects_annual"]["sql"])
    assert (
        "{student_subjects_annual.bucket_subject} = "
        "{student_assessments.bucket_subject}" in sql
    )
    assert scores["student_subjects_annual"]["relationship"] == "many_to_one"
    enrollments = {j["name"]: j for j in cubes["student_school_enrollments"]["joins"]}
    ela = _norm(enrollments["student_subjects_annual_ela"]["sql"])
    assert "{student_subjects_annual_ela.discipline} = 'ELA'" in ela
    for name in ("student_subjects_annual", "student_subjects_annual_ela"):
        assert (
            cubes[name]["sql_table"]
            == "kipptaf_marts.fct_student_subject_status_annual"
        )


def test_dibels_composite_reads_the_subject_matched_join() -> None:
    cubes = _cube_docs()
    scores = {d["name"]: d for d in cubes["student_assessment_scores"]["dimensions"]}
    sql = _norm(scores["dibels_most_recent_composite"]["sql"])
    assert "CASE {student_assessments.bucket_subject}" in sql
    assert "{student_subjects_annual.latest_dibels_composite_level}" in sql
    assert "WHEN 'Math' THEN 'No Composite Score Available'" in sql
    assert "ELSE" not in sql.upper().split()


@_NEEDS_CUBE
def test_assessment_view_exposes_ddi_suite_members() -> None:
    out = _compile_model()
    assert out.returncode == 0, out.stderr[-2000:]
    view = next(
        c
        for c in json.loads(out.stdout)["cubes"]
        if c["name"] == "student_assessment_scores_view"
    )
    exposed = {d["name"].split(".", 1)[1] for d in view["dimensions"]}
    missing = [m for m in DDI_SUITE_VIEW_MEMBERS if m not in exposed]
    assert not missing, f"missing from student_assessment_scores_view: {missing}"


_COMPARISONS_FACT = "fct_assessment_comparisons"

TWINS.update(
    {
        ("student_assessment_comparisons", c): (_COMPARISONS_FACT, c)
        for c in [
            "assessment_comparison_key",
            "academic_year",
            "school_level",
            "comparison_entity",
            "comparison_demographic_group",
            "comparison_demographic_subgroup",
            "percent_proficient",
        ]
    }
)
TWINS[("student_assessment_overall_scores", "assessment_score_key")] = (
    "fct_assessment_scores_enrollment_scoped",
    "assessment_score_key",
)
TWINS[("student_assessment_comparisons", "sum_students_tested")] = (
    _COMPARISONS_FACT,
    "total_students",
)
TWINS[("student_assessment_comparisons", "sum_students_proficient")] = (
    _COMPARISONS_FACT,
    "total_proficient_students",
)

_SCORES_FACT = "fct_assessment_scores_enrollment_scoped"

TWINS.update(
    {
        **{
            ("student_assessment_scores", c): (_SCORES_FACT, c)
            for c in [
                "response_type",
                "response_type_code",
                "response_type_description",
                "response_type_root_description",
                "performance_band_label_number",
                "mastery_level",
                "is_far_below",
                "proficiency_level",
                "is_mastery",
                "scale_score",
                "percent_correct",
                "is_replacement",
                "enrollment_resolution",
                "is_progress_goal_met",
                "progress_goal_score",
                "season_progress_goal_score",
                "is_padded_benchmark_met",
                "is_next_benchmark_met",
                "is_two_rounds_below_progress_goal",
                "progress_goal_category",
                "proficiency_level_change_since_first_period",
                "proficiency_level_change_since_second_period",
            ]
        },
        ("student_assessment_administrations", "is_current_administration"): (
            "dim_assessment_administrations",
            "is_current_administration",
        ),
        ("student_assessment_expectations", "progress_goal_cohort_level"): (
            "bridge_assessment_expectations_enrollment_scoped",
            "progress_goal_cohort_level",
        ),
        ("student_assessments", "assessment_type"): ("dim_assessments", "type"),
        **{
            ("student_assessments", c): ("dim_assessments", c)
            for c in [
                "is_internal_assessment",
                "assessment_family",
                "module_type",
                "module_code",
                "academic_subject",
                "grade_level_tested",
                "bucket_subject",
                "category",
            ]
        },
        **{
            (cube, c): ("dim_student_enrollments", c)
            for cube, cols in [
                (
                    "student_latest_enrollments",
                    [
                        "student_enrollment_key",
                        "student_key",
                        "is_latest_enrollment",
                    ],
                ),
                (
                    "student_latest_middle_school_enrollments",
                    [
                        "student_enrollment_key",
                        "student_key",
                        "location_key",
                        "is_latest_middle_school_enrollment",
                    ],
                ),
            ]
            for c in cols
        },
        ("student_assessment_administrations", "administration_period"): (
            "dim_assessment_administrations",
            "administration_period",
        ),
        ("student_assessment_administrations", "source_assessment_id"): (
            "dim_assessment_administrations",
            "source_assessment_id",
        ),
        ("student_assessments", "title"): ("dim_assessments", "title"),
        ("locations", "grade_band"): ("dim_locations", "grade_band"),
        **{
            ("locations", c): ("dim_locations", c)
            for c in [
                "head_of_school_staff_key",
                "school_leader_staff_key",
                "operations_director_staff_key",
                "school_id",
            ]
        },
        **{
            ("student_assessment_goals", c): ("dim_assessment_goals", c)
            for c in [
                "assessment_goal_key",
                "grade_goal",
                "school_goal",
                "region_goal",
                "organization_goal",
                "grade_band_goal",
                "assessment_band_goal",
                "quarterly_assessment_goal",
                "grade_goal_differentiated",
                "school_goal_differentiated",
                "region_goal_differentiated",
                "response_type_code",
                "starting_score_goal",
                "round_growth_goal",
                "cumulative_growth_goal",
                "benchmark_goal",
                "benchmark_goal_padded",
            ]
        },
        **{
            ("student_school_enrollments", c): ("dim_student_enrollments", c)
            for c in [
                "is_504",
                "is_tutoring",
                "is_self_contained",
                "is_out_of_district",
                "is_ell",
                "is_iep",
                "iep_classification",
                "special_education_code",
                "special_education_name",
                "special_education_placement",
                "is_meal_eligible",
                "meal_eligibility",
            ]
        },
        ("homeroom_course_section", "homeroom_name"): (
            "dim_course_sections",
            "section_label",
        ),
        ("homeroom_course_section", "homeroom_section_number"): (
            "dim_course_sections",
            "identifier",
        ),
        **{
            (cube, c): (
                "fct_student_subject_status_annual",
                c,
            )
            for cube in ("student_subjects_annual", "student_subjects_annual_ela")
            for c in [
                "student_subject_annual_key",
                "student_key",
                "academic_year",
                "discipline",
                "prior_year_state_test_proficiency",
                "is_prior_year_low_25",
                "bucket",
            ]
        },
        **{
            (cube, "latest_dibels_composite_level"): (
                "fct_student_subject_status_annual",
                "latest_dibels_composite_level",
            )
            for cube in ("student_subjects_annual", "student_subjects_annual_ela")
        },
        ("courses", "is_foundations"): ("dim_courses", "is_foundations"),
        ("courses", "is_sipps"): ("dim_courses", "is_sipps"),
        ("student_attendance_enrollment_daily", "n_absent_days_rolling_90"): (
            "fct_student_attendance_enrollment_daily",
            "n_absent_days_rolling_90",
        ),
        ("student_assessment_administrations", "academic_year"): (
            "dim_assessment_administrations",
            "academic_year",
        ),
        ("student_assessment_administrations", "test_type"): (
            "dim_assessment_administrations",
            "test_type",
        ),
        **{
            ("student_assessment_expectations", c): (
                "bridge_assessment_expectations_enrollment_scoped",
                c,
            )
            for c in [
                "assessment_expectation_key",
                "response_type_code",
                "is_internal_expected",
                "is_progress_goal_expected",
            ]
        },
        **{
            ("student_assessment_goal_counts", c): ("dim_assessment_goals", c)
            for c in ["assessment_goal_key", "grade_level"]
        },
    }
)

PHRASES.update(
    {
        # DIBELS Benchmark participation and goals
        "student_assessment_expectations.round_status": [
            "The dashboard's Fully Tested instead needs every measure",
            "Use it to list students",
        ],
        "student_assessment_expectations.pct_tested": [
            "DIBELS % participation",
            "has not opened yet reads 0%",
        ],
        "student_assessment_expectations_view": [
            "reads all not tested until it opens",
            "data quality flag",
            "A scores-side grade drops the students who never tested",
        ],
        "student_assessment_goal_counts.sum_region_students_needed": [
            "not summed from its schools",
        ],
        "student_assessment_goals_view": [
            "Never add school goals to region goals",
            "The gap pairs the goal with results from its administration_period",
            "BOY goals are for MOY",
            "cannot get that region's gap",
        ],
        # Scores cube dimensions
        "student_assessment_scores.response_type": [
            "not_taken",
            "strand or domain rollup",
            "Not additive across values",
            "default to overall",
        ],
        "student_assessment_scores.response_type_code": [
            "8.EE.C.8b",
            "an empty string, not null",
            "never average",
            "summed count_proficient",
            "group on response_type_description",
        ],
        "student_assessment_scores.response_type_description": [
            "capitalization or spacing variants"
        ],
        "student_assessment_scores.response_type_root_description": [
            "Florida's own standards",
            "every Illuminate and Focus Assessments standard row",
            "not a domain",
            "1 row per subject",
        ],
        "student_assessment_scores.performance_band_label_number": [
            "Illuminate and Focus Assessments and state tests only; null for every other source",
            "Not comparable across assessments",
            "across response types",
            "compare mastery_level instead",
        ],
        "student_assessment_scores.pct_students_below": [
            "percent of students",
            "Far Below included",
            "Filter response_type to overall",
            "Filter assessment_family to internal or state",
        ],
        "student_assessment_scores.pct_students_far_below": [
            "Filter response_type to overall",
            "Filter assessment_family to internal or state",
        ],
        "student_assessment_scores.mastery_level": [
            "band numbers do not",
            "name both assessments",
        ],
        "student_assessment_scores.pct_students_at_level": [
            "Group by mastery_level",
            "add to 100% only when each student has 1 score",
            "rather than filtering on it",
            "Filter assessment_family to internal or state",
        ],
        "student_assessment_scores.count_students_banded": [
            "Group by mastery_level",
            "can add up to more than the ungrouped total",
            "Filter assessment_family to internal or state",
        ],
        "student_assessment_scores.proficiency_level": [
            "Tested Out",
            "Graduation Ready",
            "Tier-movement rates are not comparable",
            "filter it with notSet",
            "no verdict nearly all carry Tested Out",
            "the same without Partially Met Expectations",
        ],
        "student_assessment_scores.is_mastery": [
            "Early On is a looser bar",
            "Illuminate rate mixes different bars",
            "Focus Assessments, Level 3 and up",
            "Focus Assessments tests with no band set",
            "Mid or Above Grade Level instead",
        ],
        "student_assessment_scores.scale_score": [
            "compresses at higher grades",
            "not a percent of the BOY score",
        ],
        "student_assessment_scores.percent_correct": [
            "Illuminate and Focus Assessments only; null for every other source",
            "0 to 100 scale",
        ],
        "student_assessment_scores.is_replacement": [
            "i-Ready, DIBELS and STAR",
            "Never TRUE here",
        ],
        "student_assessment_scores.enrollment_resolution": [
            "active on the test date",
            "Filter to subject_section",
        ],
        "student_assessment_scores.date_taken": [
            "date_day and academic_year",
            "find the most recent diagnostic; administration_period",
        ],
        # Scores cube measures
        "student_assessment_scores.count_assigned": [
            "widest of 3 nested counts",
            "use count_taken",
        ],
        "student_assessment_scores.count_taken": [
            "DIBELS Tested Out subtests",
            "Early Literacy and nearly all kindergarten",
            "how many assessments were taken",
        ],
        "student_assessment_scores.count_scored": [
            "denominator of pct_proficient",
            "the n the rate rests on",
        ],
        "student_assessment_scores.count_proficient": [
            "numerator of pct_proficient",
            "how many were proficient",
        ],
        "student_assessment_scores.pct_taken": [
            "meaningful only within Illuminate",
            "Filter assessment_type to illuminate",
            "no participation rate for Focus Assessments",
        ],
        "student_assessment_scores.pct_proficient": [
            "the mastery bar behind it differs by source",
            "never multiply it by count_assigned",
        ],
        "student_assessment_scores.count_students": [
            "has timed out at standard grain",
            "count_taken",
            "report it as assessments taken, not students",
        ],
        "student_assessment_scores.count_assessments": [
            "not sittings",
            "Illuminate and Focus Assessments only",
            "each source numbers its own assessments",
            "thin base",
        ],
        "student_assessment_scores.avg_percent_correct": [
            "Illuminate and Focus Assessments only; null for every other source",
        ],
        "student_assessment_scores._count_scale_score": [
            "every source except Illuminate and Focus Assessments",
        ],
        "student_assessment_scores.pct_proficient_formative": [
            "excludes every other module type",
            'Not "all internal checkpoints"',
            "Pools Illuminate and Focus Assessments rows",
        ],
        # Assessments cube
        "student_assessments.assessment_type": [
            "filter assessment_family instead",
            "computer-adaptive",
            "select a source",
            "college (SAT, ACT and PSAT, Official and Practice)",
            "carry no scores on this view today",
        ],
        "student_assessments.is_internal_assessment": [
            "KIPP-authored interims, Illuminate and Focus Assessments",
            "internal source can change between years",
            "Filter assessment_family instead to select any kind of source",
        ],
        "student_assessments.assessment_family": [
            "vendor_diagnostic (iready, dibels and star)",
            "filter assessment_type to select 1 source",
            "report them per source rather than pooled",
        ],
        "student_assessments.module_type": [
            "UA (Unit Assessment)",
            "WPP (Writing Process Piece)",
            "pct_proficient_formative covers only",
        ],
        "student_assessments.module_code": [
            "DIBELS: Composite",
            "Always pair it with academic_subject",
            "not reliably chronological",
        ],
        "student_assessments.academic_subject": [
            "Math and Reading",
            "Text Study",
            "open decision",
        ],
        "student_assessments.grade_level_tested": [
            "0 is kindergarten",
            "end-of-course",
            "filter grade_level instead",
        ],
        # Administrations and shared cubes
        "student_assessment_administrations.administration_period": [
            "Outside Round",
            "FL end-of-course and science: PM3",
            "use MOY",
            "Fall, Winter or Spring for STAR",
            "never sort by date_taken",
            "Null for Illuminate, Focus Assessments and AP",
        ],
        "student_assessment_administrations.source_assessment_id": [
            "Illuminate and Focus Assessments only; null for every other source",
            "only together with assessment_type",
            "count_assessments",
        ],
        "locations.grade_band": [
            "a school attribute, not a student's grade",
            "A grade_band filter is a school filter",
        ],
        "courses.is_foundations": [
            "not a record of intervention services delivered",
        ],
        # The assessment view
        "student_assessment_scores_view": [
            "Enrollment-scoped",
            "covers Illuminate, i-Ready and DIBELS Progress Monitoring",
            "filter or group DIBELS questions by test_type",
            "There is no growth measure",
            "calibration difference",
            "which sitting counts is an open decision",
            "Repeat sittings inflate count_scored and pull pct_proficient down",
            "will not reconcile",
            "Coverage is uneven",
            "Query this view",
            "Stored Last, First",
            "release lag",
            "spiral review",
            "Resolve a name against staff_directory",
            "The only intervention signal on this view",
            "report each source's years as its own series",
        ],
    }
)


def _staff_pii_scoped_members() -> set[str]:
    # access.js STAFF_SENSITIVE_SCOPE_BY_MEMBER is the one list of members gated
    # by staff_pii_scope; read it so a newly registered member is checked too.
    return set(
        re.findall(r'^\s+(\w+): "staff_pii_scope",$', ACCESS_JS.read_text(), re.M)
    )


def test_staff_pii_members_are_only_exposed_behind_staff_pii_groups() -> None:
    # A staff_pii_scope member on a view with any policy group outside the
    # staff-pii-<scope> tiers (e.g. the open staff-directory group) is readable
    # by every resolved viewer, network-wide.
    members = _staff_pii_scoped_members()
    # Guard against a registry-format change making the check vacuous.
    assert "status_reason" in members and "personal_email" in members, members

    offenders = []
    exposed_somewhere: set[str] = set()
    for path in CUBE_MODEL_DIR.rglob("views/**/*.yml"):
        doc = yaml.safe_load(path.read_text()) or {}
        for view in doc.get("views", []) or []:
            # Student cubes reuse names like birth_date; only staff-cube
            # sources count (staff-domain cubes are named staff*).
            sensitive = {
                exposed
                for exposed, qualified in _view_member_to_qualified_name(view).items()
                if exposed in members and qualified.startswith("staff")
            }
            if not sensitive:
                continue
            exposed_somewhere |= sensitive
            groups = [p.get("group") for p in view.get("access_policy", []) or []]
            open_groups = [g for g in groups if not str(g).startswith("staff-pii-")]
            if not groups or open_groups:
                offenders.append(
                    f"{path}: view {view['name']!r} exposes {sorted(sensitive)} "
                    f"under non-staff-pii groups {open_groups or '[no policy]'}"
                )
    assert not offenders, (
        "staff_pii_scope member exposed outside staff-pii-* groups:\n"
        + "\n".join(offenders)
    )
    assert exposed_somewhere == members, (
        f"registered but exposed by no view: {sorted(members - exposed_somewhere)}"
    )


# Refs #6417, #6415: the DDI Suite owner decided unscored assessments do not
# count, and the goal measures cover internal assessments only.
@pytest.mark.parametrize(
    "helper",
    [
        "_max_grade_goal_differentiated",
        "_max_school_goal_differentiated",
        "_max_region_goal_differentiated",
        "_sum_proficient_internal",
        "_count_scored_internal",
    ],
)
def test_goal_helpers_read_scored_internal_rows(helper: str) -> None:
    """Every goal-measure helper reads only scored internal-assessment rows.

    Goal and rate come from the same rows: count_scored's rows, narrowed to
    internal assessments. An unscored assessment cannot set the goal, and a
    state test or vendor diagnostic in the slice moves neither goal nor rate.
    """
    members = _members(_cube_docs()["student_assessment_scores"])

    def filter_set(name: str) -> set[str]:
        return {_norm(f["sql"]) for f in members[name].get("filters", [])}

    scored = filter_set("count_scored")
    assert "{CUBE}.is_mastery IS NOT NULL" in scored
    internal = _norm("{student_assessments.is_internal_assessment} IS TRUE")
    assert filter_set(helper) == scored | {internal}


def test_goal_measures_use_internal_rate() -> None:
    """No goal measure compares its goal with the all-source pct_proficient."""
    members = _members(_cube_docs()["student_assessment_scores"])
    goal_measures = [
        "grade_goal_distance",
        "school_goal_distance",
        "region_goal_distance",
        "grade_goal_status",
    ]
    for name in goal_measures:
        sql = members[name]["sql"]
        assert "{_pct_proficient_internal}" in sql, name
        assert "{pct_proficient}" not in sql, name


# Refs #6415: the owner's internal-assessment scope applies to every query.
def test_assessment_view_filters_every_query_to_reporting_scope() -> None:
    """Every student-group query on the scores view drops out-of-scope rows.

    The scope lives in the row-level filter, not in guidance, so no caller can
    skip it. test_pre_aggregation_covers_row_level_scoping_members keeps the
    rollup carrying the member.
    """
    path = (
        CUBE_MODEL_DIR / "views/student_assessments/student_assessment_scores_view.yml"
    )
    view = yaml.safe_load(path.read_text())["views"][0]
    policies = view.get("access_policy", []) or []
    assert policies, "student_assessment_scores_view has no access_policy"
    for policy in policies:
        filters = policy.get("row_level", {}).get("filters", []) or []
        scope = [f for f in filters if f.get("member") == "is_in_reporting_scope"]
        assert scope, f"group {policy.get('group')!r} lacks the scope filter"
        assert scope[0].get("operator") == "equals"
        assert [str(v).lower() for v in scope[0].get("values", [])] == ["true"]


def _model_meta():
    """Load cube-match's model_meta, the module that writes verdicts."""
    import importlib.util
    import sys

    if "cube_match" not in sys.modules:
        pkg = REPO_ROOT / "scripts" / "cube_match"
        spec = importlib.util.spec_from_file_location(
            "cube_match", pkg / "__init__.py", submodule_search_locations=[str(pkg)]
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules["cube_match"] = module
        spec.loader.exec_module(module)
    # trunk-ignore(pyright/reportMissingImports): registered just above
    from cube_match import model_meta

    return model_meta


MARTS_DIR = REPO_ROOT / "src" / "dbt" / "kipptaf" / "models" / "marts"


@_NEEDS_CUBE
def test_validated_measures_rest_on_current_sql() -> None:
    # A verdict rests on the measure's compiled SQL and its mart's .sql file;
    # a change to either must set it back to in_progress in the same PR.
    mm = _model_meta()
    stale = mm.stale(CUBE_MODEL_DIR, MARTS_DIR, CUBE_MODEL_DIR.parent)
    assert not stale, (
        "These measure verdicts rest on changed SQL: "
        + ", ".join(f"{loc.view_member} ({why})" for loc, why in stale)
        + ". Run `uv run python -m scripts.cube_match reset` and commit the result."
    )


def test_validation_blocks_agree_with_their_view_override() -> None:
    # A view override replaces the measure's whole meta in that view, so the
    # verdict must be copied there, or /v1/meta serves the view without it.
    mm = _model_meta()
    for member, (cube, measure, _, override) in mm._view_index(CUBE_MODEL_DIR).items():
        if not override:
            continue
        try:
            loc = mm.locate(member, CUBE_MODEL_DIR, MARTS_DIR)
        except ValueError:
            continue  # a dimension: dimensions get no verdict
        assert mm.override_validation(loc) == mm.read_validation(loc), (
            f"{member}: the view override's validation differs from {cube}.{measure}'s"
        )
