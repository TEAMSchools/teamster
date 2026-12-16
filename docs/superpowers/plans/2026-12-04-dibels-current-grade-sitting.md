# DIBELS current-grade sitting pick Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Keep each student's DIBELS Benchmark sitting at their current SIS
grade, by moving the DIBELS chain into `assessments/` and teaching the layer
check to keep A2 baseline lines.

**Architecture:** 4 Amplify intermediates move to
`src/dbt/kipptaf/models/assessments/intermediate/` (names unchanged) so
`int_amplify__benchmark_student_summary` may join
`int_students__student_enrollments`. Its `rn_sitting` pick sorts the SIS-grade
sitting first. `scripts/check_dbt_standard.py` learns that an `A2` baseline line
stays valid while its read exists.

**Tech Stack:** dbt (BigQuery), Python 3 (pytest), Dagster asset keys derived
from dbt schema.

**Spec:**
`docs/superpowers/specs/2026-12-04-dibels-current-grade-sitting-design.md`

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/cbini/feat/claude-dibels-current-grade-sitting`.
  Every `git` call uses `git -C <worktree>`; every path is absolute under it.
  Run `uv run` from the worktree. Never bare `python`/`dbt`.
- Read files under `src/dbt/`, `.claude/rules/`, `.claude/skills/` with the Read
  tool, never `cat`.
- Model names do not change. Do not drop anything in `kipptaf_amplify`.
- "Current grade" = `int_students__student_enrollments.grade_level` where
  `rn_year = 1`, joined on student number, `academic_year` and
  `_dbt_source_project`.
- Sort order for `rn_sitting`: SIS-grade match first, then
  `device_date desc, sync_date desc, assessment_grade desc`. An empty
  current-grade sitting beats a scored off-grade one.
- A5 exemptions: exactly `rn_sitting` (on
  `int_amplify__benchmark_student_summary`) and `rn_highest` (on
  `int_amplify__all_assessments`). Any other pick the check flags: stop and ask.
- No student numbers or other PII in commits, PR text or issue comments.
- Before any push touching `src/dbt/` files with `amplify` or `dibels` in the
  path, ask Charlie verbatim: "We need to update the skill and ref doc — do you
  authorize the update checks?"
- Commit messages end with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; stage with
  `git add -u` plus named new files.

## Review Focus

- A student with sittings but no SIS stint that year: the later sitting still
  wins (unit test case 2, Task 3).
- A student whose SIS grade changed mid-year (2 stints): `rn_year = 1` gives the
  latest stint, and the join must not fan out sittings (grain test, Task 3 Step
  6).
- Regions sharing a student number: the join includes `_dbt_source_project`
  (Task 3 SQL, checked by the grain test).
- `--write-baseline` run by a later developer: A2 lines survive while the read
  exists (Task 1 test).
- An A2 line whose `rpt_` moved onto a mart: the check reports it stale (Task 1
  test).

---

### Task 1: Layer check keeps A2 baseline lines

**Files:**

- Modify: `scripts/check_dbt_standard.py` (`compare` at `:561`,
  `_write_baseline` at `:644`, `main` at `:654`)
- Test: `tests/scripts/test_check_dbt_standard.py` (next to
  `test_load_baseline_and_compare`, `:674`)
- Modify: `.claude/rules/dbt-architecture.md` (A2 "Enforced by" line)

**Interfaces:**

- Produces: `model_edges(manifest: dict) -> set[tuple[str, str]]` — every
  `(_key(model), _key(parent))` for enabled models, using `_parents`.
- Produces: `compare(violations, baseline, edges: set[tuple[str, str]] = set())`
  — same return shape; an `A2` key is stale only when `(model, detail)` is not
  in `edges`; an `A2` key is never reported as `new`.
- Produces:
  `_write_baseline(path, violations, old, edges: set[tuple[str, str]] = set())`
  — also writes every `A2` key in `old` whose `(model, detail)` is in `edges`.

- [ ] **Step 1: Write the failing tests**

```python
def test_compare_keeps_a2_line_while_read_exists(tmp_path) -> None:
    f = tmp_path / "b.tsv"
    f.write_text(
        "model\trule\tdetail\tissue\n"
        "kipptaf.rpt_x\tA2\tkipptaf.int_y\t#5812\n"
        "kipptaf.rpt_gone\tA2\tkipptaf.int_y\t#5812\n"
    )
    baseline = mod.load_baseline(f)
    edges = {("kipptaf.rpt_x", "kipptaf.int_y")}
    new, stale, missing = mod.compare([], baseline, edges)
    assert new == []
    assert stale == [("kipptaf.rpt_gone", "A2", "kipptaf.int_y")]
    assert missing == []


def test_write_baseline_keeps_a2_lines(tmp_path) -> None:
    f = tmp_path / "b.tsv"
    old = {
        ("kipptaf.rpt_x", "A2", "kipptaf.int_y"): "#5812",
        ("kipptaf.rpt_gone", "A2", "kipptaf.int_y"): "#5812",
    }
    v = [mod.Violation("kipptaf.a", "A1", "kipptaf.p", "error", "")]
    mod._write_baseline(f, v, old, {("kipptaf.rpt_x", "kipptaf.int_y")})
    assert mod.load_baseline(f) == {
        ("kipptaf.a", "A1", "kipptaf.p"): "",
        ("kipptaf.rpt_x", "A2", "kipptaf.int_y"): "#5812",
    }
```

Add a `model_edges` test using the file's existing manifest fixture helpers: a
model with 1 parent yields exactly `{(model_key, parent_key)}`.

- [ ] **Step 2: Run them to verify they fail**

Run:
`uv run pytest tests/scripts/test_check_dbt_standard.py -k "a2 or model_edges" -q`
Expected: FAIL (`compare()` takes 2 positional arguments; no `model_edges`).

- [ ] **Step 3: Implement `model_edges`, the `compare` and `_write_baseline`
      changes, and pass `model_edges(manifest)` to both from `main`**

- [ ] **Step 4: Run the whole check test file**

Run: `uv run pytest tests/scripts/test_check_dbt_standard.py -q` Expected: all
pass (existing tests unchanged).

- [ ] **Step 5: Update A2's "Enforced by" in
      `.claude/rules/dbt-architecture.md`**

Text: "Enforced by: review. The baseline can record a known A2 gap with rule
`A2` and its mart issue; `dbt-layer-check` keeps the line while the read exists
and fails it once the read is gone."

- [ ] **Step 6: Commit**

`refactor(scripts): keep A2 baseline lines while the read exists` with
`Refs #6606`.

### Task 2: Move the DIBELS chain into `assessments/`

**Files:**

- Move (`git -C <wt> mv`), `.sql` and `properties/*.yml` for each, from
  `src/dbt/kipptaf/models/amplify/intermediate/` to
  `src/dbt/kipptaf/models/assessments/intermediate/`:
  `int_amplify__benchmark_student_summary`, `int_amplify__all_assessments`,
  `int_amplify__pm_met_criteria`, `int_amplify__pm_met_criteria_aimline`
- Modify: `src/dbt/kipptaf/standard-baseline.tsv`
- Modify: the moved properties yml of `int_amplify__benchmark_student_summary`
  and `int_amplify__all_assessments` (A5 exemptions)

**Interfaces:**

- Consumes: Task 1's A2 handling.
- Produces: the 4 models in `assessments/intermediate/`, schema `assessments`.
  No SQL change in this task.

- [ ] **Step 1: `git mv` the 8 files**

- [ ] **Step 2: Edit the baseline**

Delete the 4 lines naming `dim_assessment_administrations` and `dim_assessments`
reading `int_amplify__all_assessments`, and `int_amplify__pm_met_criteria` /
`int_amplify__pm_met_criteria_aimline` reading
`int_students__dibels_participation_roster`. Change the rule column from `A1` to
`A2` on the 9 lines where `rpt_deanslist__reading_levels`,
`rpt_gsheets__dibels_bm_goals_calculations`,
`rpt_gsheets__dibels_pm_goal_setting`, `rpt_gsheets__mtss_rti`,
`rpt_tableau__dibels_dashboard` (4 lines) and `rpt_tableau__mtss_rti` read a
moved model. Keep their issue column.

- [ ] **Step 3: Add the A5 exemptions**

Under each model's `config.meta`, `standard_exempt: A5: <alias>: <reason>`
(shape as in `int_assessments__scaffold.yml:38`). Reasons: `rn_sitting` — the
sitting a student holds when mCLASS has 2 in 1 window, an academics rule
(#6606); `rn_highest` — a student's best score per measure per PM round, the T&L
scoring rule.

- [ ] **Step 4: Parse and run the check as CI does**

Run, from the worktree:

```bash
uv run dbt parse --project-dir src/dbt/kipptaf --no-partial-parse
git -C <wt> diff -U0 --no-renames origin/main...HEAD > <scratchpad>/pr.diff
uv run python scripts/check_dbt_standard.py --project-dir src/dbt/kipptaf --diff <scratchpad>/pr.diff
```

Commit first so the diff holds the move. Expected: exit 0. A flagged pick other
than the 2 exempted, or any other new finding: stop and report it.

- [ ] **Step 5: Confirm no logic changed**

Run:
`uv run dbt compile --select int_amplify__benchmark_student_summary int_amplify__all_assessments int_amplify__pm_met_criteria int_amplify__pm_met_criteria_aimline --project-dir src/dbt/kipptaf`
and diff each compiled file against main's compile. Expected: only the dataset
name `kipptaf_amplify` → `kipptaf_assessments` in refs between the 4 models
differs.

- [ ] **Step 6: Commit**

`refactor(dbt): move the DIBELS chain into assessments` with `Refs #6606` and
`Refs #5807`.

### Task 3: Pick the sitting at the SIS grade

**Files:**

- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/int_amplify__benchmark_student_summary.sql`
  (`sittings` CTE)
- Modify: its properties yml (unit test, model and column descriptions, test
  description)
- Modify:
  `src/dbt/kipptaf/models/amplify/mclass/intermediate/properties/int_amplify__mclass__benchmark_student_summary.yml`
  (warn test description, `:51-56`)

**Interfaces:**

- Consumes: Task 2's location.
- Produces: no new columns. `rn_sitting = 1` now selects the SIS-grade sitting.

- [ ] **Step 1: Write the failing unit test**

`unit_tests:` entry
`int_amplify__benchmark_student_summary__current_grade_sitting_wins` on the
model. Inputs: `ref("int_amplify__mclass__benchmark_student_summary")`,
`ref("int_amplify__mclass__benchmark_student_summary_unpivot")`,
`ref("int_google_sheets__dibels_expected_assessments")`,
`ref("int_students__student_enrollments")`, and
`source("amplify", "int_amplify__dds__data_farming_unpivot")` with no rows
(`format: sql`, `where false`). Use `format: sql` for any input dict format
cannot introspect.

- Student 1 (made-up id), AY2026, BOY: a grade 7 sitting with a Composite score
  dated 2026-09-01; a grade 6 sitting, no date, no scores. Both with
  `enrollment_grade = assessment_grade`. SIS stint: grade 6, `rn_year = 1`.
- Student 2: same 2 sittings, no SIS stint.
- Expected columns: `student_number`, `assessment_grade_int`, `period`. Student
  1 rows carry grade 6 only; student 2 rows carry grade 7 only.

- [ ] **Step 2: Run it to verify it fails**

Run:
`uv run dbt test --select "int_amplify__benchmark_student_summary,test_type:unit" --project-dir src/dbt/kipptaf`
Expected: FAIL — student 1 shows grade 7.

- [ ] **Step 3: Change the `sittings` CTE**

Left join `int_students__student_enrollments` as `e` with the 4 conditions in
Global Constraints, and add `(bss.assessment_grade_int = e.grade_level) desc` as
the first `rn_sitting` sort key. Keep the `enrollment_grade = assessment_grade`
filter. Select `bss.*` so the CTE's columns do not change.

- [ ] **Step 4: Run the unit test**

Same command. Expected: PASS.

- [ ] **Step 5: Update descriptions**

Model description, `assessment_grade` column, the uniqueness test's
"latest-sitting pick" line, and the mCLASS warn test: the models keep the
sitting at the student's SIS grade, then the latest; delete the wrong sitting in
mCLASS. Follow `.claude/rules/comments.md`.

- [ ] **Step 6: Build and compare to prod**

Invoke the `dbt-local-dev` skill for the exact defer flags, then build the 4
models plus `int_assessments__benchmark_expected_tests` in dev. Expected: every
error test passes. Then compare dev to prod with BigQuery MCP: row count per
model, and rows that differ on
`(academic_year, student_number, period, measure_standard, assessment_grade_int)`.
Expected: only 1 student's AY2026 BOY rows differ in
`int_amplify__benchmark_student_summary`; that student's 10 BOY->MOY PM rows
leave `int_amplify__all_assessments`. Report counts only, no ids.

- [ ] **Step 7: Lint and commit**

Run
`/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <changed sql and yml> </dev/null`
with cwd in the worktree. Fix findings (formatting is the hook's). Commit
`feat(dbt): keep the DIBELS Benchmark sitting at the student's SIS grade` with
`Closes #6606`.

### Task 4: Reference doc and skill

**Files:**

- Modify: `docs/models/dibels-dashboard-data-model.md`
- Modify: `.claude/skills/dibels-dashboard/references/model-architecture.md`,
  `references/diagnosing.md`, and any other skill file the sweep finds

- [ ] **Step 1: Sweep for stale references**

Run:
`rg -n "kipptaf_amplify\.int_amplify__(benchmark_student_summary|all_assessments|pm_met_criteria)|amplify/intermediate/int_amplify__(benchmark_student_summary|all_assessments|pm_met_criteria)" --glob '*.{sql,yml,md,py}' .`
Fix each hit outside `docs/superpowers/` (old specs and plans stay as written).

- [ ] **Step 2: Write the rule down**

Reference doc: the SIS-grade pick, that an empty current-grade sitting wins and
the student reads Not Tested, the new dataset, and that it is Marya's rule, not
to be "corrected". Skill: the same rule in `model-architecture.md` next to the
Benchmark branch; in `diagnosing.md`, the 2026-12-04 measurement (8 windows with
2 enrolled-grade sittings across AY2025-AY2026; 1 picks differently).

- [ ] **Step 3: Lint and commit**

`trunk check --force --no-fix` on the changed markdown. Commit
`docs(dbt): record the DIBELS current-grade sitting rule` with `Refs #6606`.

### Task 5: PR and tracking

- [ ] **Step 1: Ask the skill question** (Global Constraints) and wait.

- [ ] **Step 2: Push and open the PR**

Body from `.github/pull_request_template.md`: `Closes #6606`, `Refs #5807`,
`#6607` as the deferred screener fix; Reviewer Notes name the 1-student change
(no id), the dataset and Dagster asset key move (`kipptaf/amplify/…` →
`kipptaf/assessments/…`), and the A2 baseline change.

- [ ] **Step 3: Comment on issues**

#5809: its 2 DIBELS lines are fixed by this PR. #5810, #5811, #5812: the listed
lines moved from A1 to A2 and still need a DIBELS PM mart. Link the PR.

- [ ] **Step 4: Watch CI and process `claude-review`** per `pr-ci-review` and
      `superpowers:receiving-code-review`.
