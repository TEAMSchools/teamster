# Cube Dry-Run Check Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development or superpowers:executing-plans to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** A local pytest check that fails when any Cube multi-stage measure
stops planning in BigQuery, against prod or a dev schema.

**Architecture:** A node script compiles a Cube query to BigQuery SQL offline,
through the same API-gateway path as Cube's `/sql` endpoint, with a fixed
security context. A pytest module enumerates the query cases from the model
files, compiles each, and dry-runs it with the developer's ADC. Two rule lines
tell Claude when to run it.

**Tech Stack:** Node (Cube packages already in `src/cube/node_modules`), Python
pytest, `google-cloud-bigquery`, PyYAML.

**Spec:** `docs/superpowers/specs/2026-12-15-cube-dry-run-check-design.md`

## Global Constraints

- The test file is `tests/cube/test_cube_dry_run.py`. Add it to no workflow.
- Enumerate `multi_stage: true` + `public: true` measures from the model files;
  never hardcode the measure list.
- Security context: `student` group, `allowed_student_abbreviations` = every
  `abbreviation` in `kipptaf_marts.dim_locations`, read at test time. Compiled
  SQL must not contain `1 = 0`.
- Cases per measure, per view that includes it: alone; + `count_students` (when
  the view exposes it); + `count_students` + `is_iep` (when the view exposes
  both).
- Filters: `response_type` = `overall` where the view has it; `academic_year` =
  the current year from `dim_dates.is_current_academic_year`, never a literal.
- Dry run: `QueryJobConfig(dry_run=True, use_query_cache=False)`, project
  `teamster-332318`, developer ADC.
- Option `--cube-marts-dataset <dataset>`, default `kipptaf_marts`. A
  non-default dataset rewrites `kipptaf_marts.<table>` only for tables that
  exist in it.
- No silent skips: missing ADC or missing `src/cube/node_modules` fails with a
  message naming the fix.
- Never run bare `python`/`dbt`; use `uv run`.

## Review Focus

1. A view whose `access_policy` denies the fixed context: expect a failure
   naming the view, never a pass on `1 = 0` SQL (Task 1 test
   `test_compile_sql_reaches_rows`).
2. A share whose grouping dimension is surfaced through a `prefix: true` join:
   expect the case to resolve the prefixed view member name, not error (Task 2
   test `test_group_dims_resolve_to_view_members`).
3. A dev dataset missing some marts: expect only existing tables rewritten (Task
   3 test `test_rewrite_only_existing_tables`).
4. Expired ADC: expect one clear failure, not N cryptic ones (Task 3 test
   `test_bigquery_client_fails_clearly`, mocked).
5. A query that fails for a reason other than planning (bad member name): still
   a failure, with BigQuery's message in the assert text (Task 3, assert message
   format).

---

### Task 1: Offline SQL compiler script

**Files:**

- Create: `src/cube/compile-sql.js`
- Create: `tests/cube/conftest.py` (shared helpers below)
- Test: `tests/cube/test_cube_dry_run.py`

**Interfaces:**

- Produces: `node src/cube/compile-sql.js <modelDir>` reads one JSON object on
  stdin, `{"query": <Cube REST query>, "securityContext": {...}}`, and writes
  `{"sql": "<BigQuery SQL with params inlined>"}` on stdout. Exit 1 with the
  error on stderr when compiling fails.
- Produces in `tests/cube/conftest.py`:
  `compile_sql(query: dict, security_context: dict) -> str` (runs the script,
  raises `AssertionError` naming the fix when `src/cube/node_modules` is
  missing).

- [ ] **Step 1: Write the failing test** in `tests/cube/test_cube_dry_run.py`:

```python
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
```

- [ ] **Step 2: Run it:**
      `uv run pytest tests/cube/test_cube_dry_run.py::test_compile_sql_reaches_rows -v`.
      Expected: FAIL (`compile_sql` undefined).

- [ ] **Step 3: Implement `compile-sql.js`.** Approach: build a
      `CubejsServerCore` from `@cubejs-backend/server-core` with
      `schemaPath: <modelDir>`, `dbType: "bigquery"`, a stub `driverFactory`,
      `devServer: false`, any `apiSecret`, and
      `contextToGroups: ({ securityContext }) => securityContext.groups`. Do NOT
      load `cube.js` (its hooks call BigQuery). Get the gateway with
      `core.apiGateway()` and call its
      `sql({ query, context: { securityContext, requestId }, res })` with a
      `res` that captures the payload. That path runs `normalizeQuery`,
      `applyRowLevelSecurity` and `getSql`, as `/sql` does
      (`api-gateway/dist/src/gateway.js` around the `applyRowLevelSecurity`
      call). Inline the `?` params into the SQL as BigQuery literals (strings
      quoted and escaped, `CAST(? AS ...)` kept). Set `CUBEJS_DEV_MODE=false`
      before requiring, as `compile-meta.js` does. Add `compile_sql` to
      `tests/cube/conftest.py`.

- [ ] **Step 4: Run the test.** Expected: PASS. Also compare by eye with the
      prod Cube MCP `sql` output for the same query: same CTE count and the same
      `abbreviation IN` filter.

- [ ] **Step 5: Commit**
      `feat(cube): compile a Cube query to BigQuery SQL offline`.

### Task 2: Case enumeration

**Files:**

- Modify: `tests/cube/test_cube_dry_run.py`

**Interfaces:**

- Consumes: compiled `/meta` from `src/cube/compile-meta.js` (view member
  names), model YAML under `src/cube/model/`.
- Produces:
  `@dataclass Case(view: str, measure: str, variant: str, query: dict)` with
  `variant` in `{"alone", "with_count", "with_count_iep"}`, and
  `build_cases(current_year: int) -> list[Case]`.

Grouping dimensions: for a public multi-stage measure, collect `grain.exclude`
from the measure and from each `{helper}` its `sql` references. Map each cube
dimension to the view member that surfaces it (bare `<dim>` or
`<prefix>_<dim>`), using the compiled `/meta`. A measure with only
`grain.include` (the `sum_region_students_needed*` set) gets no grouping
dimension.

- [ ] **Step 1: Write the failing tests:**

```python
def test_cases_cover_every_public_multi_stage_measure():
    cases = build_cases(current_year=2025)
    measures = {c.measure.split(".")[1] for c in cases}
    assert {"pct_students_at_level", "pct_students_by_iready_placement",
            "pct_students_by_growth_since_first_period",
            "pct_students_by_growth_since_second_period",
            "sum_region_students_needed"} <= measures

def test_share_gets_three_variants():
    cases = [c for c in build_cases(2025)
             if c.measure == "student_assessment_scores_view.pct_students_at_level"]
    assert {c.variant for c in cases} == {"alone", "with_count", "with_count_iep"}
    iep = next(c for c in cases if c.variant == "with_count_iep")
    assert "student_assessment_scores_view.mastery_level" in iep.query["dimensions"]
    assert "student_assessment_scores_view.is_iep" in iep.query["dimensions"]

def test_goals_measure_gets_alone_only():
    cases = [c for c in build_cases(2025) if c.measure.endswith(".sum_region_students_needed")]
    assert {c.variant for c in cases} == {"alone"}

def test_group_dims_resolve_to_view_members():
    meta_names = view_member_names()  # from compile-meta.js
    for c in build_cases(2025):
        for d in c.query["dimensions"]:
            assert d in meta_names, d
```

- [ ] **Step 2: Run them.** Expected: FAIL (`build_cases` undefined).
- [ ] **Step 3: Implement `build_cases` and `view_member_names`** (YAML parsing
      with PyYAML; filters as in Global Constraints).
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Commit** `test(cube): enumerate multi-stage dry-run cases`.

### Task 3: Dry run, dataset option, failure messages

**Files:**

- Modify: `tests/cube/conftest.py` (add `pytest_addoption` for
  `--cube-marts-dataset`, and a session fixture `bq_client`)
- Modify: `tests/cube/test_cube_dry_run.py`

**Interfaces:**

- Consumes: `compile_sql`, `build_cases`.
- Produces: `rewrite_marts(sql: str, dataset: str, existing: set[str]) -> str`,
  `test_multi_stage_plans(case)` parametrized over `build_cases(...)` with
  `ids=f"{view}:{measure}:{variant}"`.

- [ ] **Step 1: Write the failing tests:**

```python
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
    with pytest.raises(pytest.fail.Exception, match="gcloud auth application-default login"):
        make_bq_client()
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement** `rewrite_marts` (word-boundary regex on
      `kipptaf_marts\.(\w+)`), `make_bq_client()` (fails via `pytest.fail` with
      the login command on `DefaultCredentialsError`), the option, the
      `existing` set (`INFORMATION_SCHEMA.TABLES` of the dev dataset), the
      current year and abbreviation queries, and `test_multi_stage_plans`.
      Assert message:
      `f"{case.view}:{case.measure}:{case.variant} failed to plan: {err}"`.
- [ ] **Step 4: Run the whole module against prod:**
      `uv run pytest tests/cube/test_cube_dry_run.py -v 2>&1 | tail -n 30`.
      Expected: all PASS.
- [ ] **Step 5: Commit**
      `test(cube): dry-run every multi-stage case in BigQuery`.

### Task 4: Prove it catches #6795, and add the rules

**Files:**

- Modify: `.claude/rules/cube-authoring.md`
- Modify: `src/dbt/kipptaf/models/marts/CLAUDE.md`

- [ ] **Step 1: Build the pre-#6820 chain in dev.** In a throwaway detached
      worktree at `5f191c14b4`, run
      `uv run dbt run --target dev --full-refresh --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod --select int_students__bucket_status int_students__enrollment_status_rollup dim_student_enrollments`
      with `--project-dir` pointing at that worktree's `src/dbt/kipptaf`. Expect
      a view→table hiccup; retry once.
- [ ] **Step 2: Run the check against it:**
      `uv run pytest tests/cube/test_cube_dry_run.py -k with_count --cube-marts-dataset zz_cbini_kipptaf_marts -v 2>&1 | tail -n 30`.
      Expected: at least `pct_students_at_level:with_count` FAILS with "query is
      too complex". Then rebuild the current chain in dev from this branch and
      re-run; expected PASS. Remove the throwaway worktree.
- [ ] **Step 3: Add the rules.** `cube-authoring.md`, under _Authoring
      conventions_: before pushing a change to `src/cube/model/`, run
      `uv run pytest tests/cube/test_cube_dry_run.py`; no workflow runs it.
      `marts/CLAUDE.md`: after a `--target dev` build of a change to a mart Cube
      reads, or anything upstream of one, run it with
      `--cube-marts-dataset zz_<user>_kipptaf_marts`. Each line says the check
      uses your own ADC.
- [ ] **Step 4: Lint:**
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <changed files> </dev/null`.
      Expected: no issues.
- [ ] **Step 5: Commit**
      `docs(claude): run the Cube dry-run check before pushing`.
