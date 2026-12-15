# Camden and Paterson EdPlan 504 Load Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development or superpowers:executing-plans to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** Load EdPlan's 504 student report for Camden and Paterson the way
Newark's loads today, through the kipptaf union, so
`int_students__section_504_plans` and `dim_student_504_status` cover all 3 NJ
regions.

**Architecture:** Copy Newark's unpartitioned SFTP asset into the `kippcamden`
and `kipppaterson` code locations and add it to each EdPlan sensor. Turn on the
edplan package's 504 source and staging model in both district dbt projects. Add
both regions to the kipptaf `stg_edplan__section_504_student_report` union. One
PR, using the single-PR cross-project CI workflow.

**Tech Stack:** Dagster (`build_sftp_file_asset`, `build_edplan_sftp_sensor`),
dbt on BigQuery (`dbt_utils.union_relations`, Avro externals).

**Spec:** [#6703](https://github.com/TEAMSchools/teamster/issues/6703), steps 1
and 2. Step 3 (AutoComm) ships later as 1 PR per region and is out of scope
here.

## Global Constraints

- PR body says `Refs #6703`, never `Closes`: the issue tracks the AutoComm PRs.
- No change to the AutoComm output. The kipptaf `s_nj_stu_x__pid_504_tf` case
  stays Newark-only, and the Camden and Paterson district wrappers stay at 20
  columns.
- File: `Reports/EDPlan-504StudentReport.csv`, 24 columns, comma, quoted, CRLF,
  same header as Newark. Verified on both SFTPs 2026-12-14.
- Paterson's `njsmart_powerschool` asset reads a different file name; leave it
  as is.
- Every `--target staging` write and every `stage_external_sources` is a shared
  write: the user authorizes each in the turn before it runs (`dbt-yaml.md`
  _Shared staging writes_). Put each in its own Bash call.
- No PII values in commits, the PR, or test fixtures.

## Review Focus

1. Camden's file goes back to its old 20-column, tab-delimited layout → the Avro
   check on the branch-deployment run reports extra fields, and the district
   `stg_` contract fails. Task 4 Step 2 reads the check before staging.
2. A `Student ID` repeated across regions → rows must not match across regions.
   The union adds `_dbt_source_project`, and the grain tests on
   `int_students__section_504_plans` and `dim_student_504_status` must pass over
   3 regions (Task 4 Step 6).
3. The AutoComm changes by accident → `edplan_504_regions` in the kipptaf
   AutoComm gains Camden and Paterson, but the `!= 'kippnewark'` guard runs
   first. Task 3 Step 3 checks the compiled case is unchanged.
4. The first prod tick after deploy fails `stage_external_sources` on an empty
   GCS prefix → launch both assets in prod right after deploy (Task 5 Step 1).
5. The sensor stops requesting `njsmart_powerschool` when both files are present
   → the new unit test asserts 2 run requests, 1 per asset.

---

### Task 1: Dagster assets and sensors for Camden and Paterson

**Files:**

- Modify:
  `src/teamster/code_locations/kippcamden/edplan/{assets,schema,sensors}.py`
- Modify:
  `src/teamster/code_locations/kipppaterson/edplan/{assets,schema,sensors}.py`
- Test: `tests/libraries/test_edplan_sensor_multi_asset.py`,
  `tests/assets/test_assets_edplan_sftp.py`

**Interfaces:**

- Produces: asset keys `[kippcamden, edplan, section_504_student_report]` and
  `[kipppaterson, edplan, section_504_student_report]`. The edplan dbt package's
  `src_edplan__section_504_student_report` already names
  `["{{ project_name }}", edplan, section_504_student_report]`, so Task 2 needs
  no key change.

- [ ] **Step 1: Write the failing unit test** in
      `tests/libraries/test_edplan_sensor_multi_asset.py`, using the existing
      `_run_sensor` helper (add `import importlib` and `import pytest`):

```python
@pytest.mark.parametrize(
    ("region", "njsmart_file"),
    [
        ("kippcamden", "NJSMART-PowerSchool.txt"),
        ("kipppaterson", "EDPlan Special Education Data Export.txt"),
    ],
)
def test_region_sensor_requests_its_504_asset(region, njsmart_file):
    sensor = importlib.import_module(
        f"teamster.code_locations.{region}.edplan.sensors"
    ).sftp_sensor

    run_requests = _run_sensor(
        [njsmart_file, "EDPlan-504StudentReport.csv"], sensor=sensor
    )

    assert {tuple(r.asset_selection or []) for r in run_requests} == {
        (AssetKey([region, "edplan", "njsmart_powerschool"]),),
        (AssetKey([region, "edplan", "section_504_student_report"]),),
    }
```

- [ ] **Step 2: Run it and confirm it fails**

Run: `uv run pytest tests/libraries/test_edplan_sensor_multi_asset.py -q`
Expected: the 2 new cases FAIL (only the njsmart request comes back); the 4
existing cases pass.

- [ ] **Step 3: Copy Newark's asset into both regions.** In each region's
      `schema.py`, add `SECTION_504_STUDENT_REPORT_SCHEMA` exactly as in
      `kippnewark/edplan/schema.py`. In `assets.py`, add
      `section_504_student_report` copied from `kippnewark/edplan/assets.py`
      (same regexes, `slugify_replacements`, `AutomationCondition.eager()`, and
      both comments) and append it to `assets`. In `sensors.py`, import it and
      pass `assets=[njsmart_powerschool, section_504_student_report]`.

- [ ] **Step 4: Run the unit tests and confirm they pass**

Run: `uv run pytest tests/libraries/test_edplan_sensor_multi_asset.py -q`
Expected: 6 passed.

- [ ] **Step 5: Add the live asset tests** to
      `tests/assets/test_assets_edplan_sftp.py`:
      `test_edplan_kippcamden_section_504` and
      `test_edplan_kipppaterson_section_504`, shaped like
      `test_edplan_kippnewark_section_504`. Run them:

Run: `uv run pytest tests/assets/test_assets_edplan_sftp.py -k section_504 -q`
Expected: 3 passed. `_test_asset` asserts the Avro check's `extras` is empty,
which covers Review Focus 1 against today's files.

- [ ] **Step 6: Validate both code locations load**

Run, for each of `kippcamden` and `kipppaterson`:
`uv run dagster-dbt project prepare-and-package --file src/teamster/code_locations/<region>/__init__.py`
then
`uv run dagster definitions validate -m teamster.code_locations.<region>.definitions 2>&1 | tail -n 5`
Expected: validation passes for both.

- [ ] **Step 7: Hand the automations doc regen to the user.** The script must
      not run in the codespace (`scripts/CLAUDE.md` _Prerequisites_). Ask the
      user to run `uv run scripts/gen-automations-doc.py` in a bootstrapped
      terminal on this branch. Expected diff in `docs/reference/automations.md`:
      only the `kippcamden` and `kipppaterson` EdPlan sensor rows, which gain
      `section_504_student_report`.

- [ ] **Step 8: Commit**

```bash
git add -u
git commit -m "feat(edplan): ingest the Camden and Paterson 504 student reports"
```

### Task 2: Turn on the 504 models in the district dbt projects

**Files:**

- Modify: `src/dbt/kippcamden/dbt_project.yml`,
  `src/dbt/kipppaterson/dbt_project.yml`

- [ ] **Step 1: Remove the disables.** In both files, delete the
      `stg_edplan__section_504_student_report: +enabled: false` block with its
      comment under `models: edplan: staging:`, and the
      `src_edplan__section_504_student_report: +enabled: false` block under
      `sources: edplan: edplan:`. Delete a parent key only if it is left empty.
      Leave `stg_edplan__njsmart_powerschool_archive` alone.

- [ ] **Step 2: Parse both projects**

Run, for each region:
`uv run dbt parse --no-partial-parse --project-dir src/dbt/<region> 2>&1 | tail -n 5`
Expected: no error, and
`grep -c section_504 src/dbt/<region>/target/manifest.json` is greater than 0.

- [ ] **Step 3: Lint and commit**

Run:
`/workspaces/teamster/.trunk/tools/trunk check --force --no-fix src/dbt/kippcamden/dbt_project.yml src/dbt/kipppaterson/dbt_project.yml </dev/null`
Expected: no findings.

```bash
git add -u
git commit -m "feat(dbt): build the 504 student report in Camden and Paterson"
```

### Task 3: Add Camden and Paterson to the kipptaf union

**Files:**

- Modify: `src/dbt/kipptaf/models/edplan/sources-kippcamden.yml`,
  `src/dbt/kipptaf/models/edplan/sources-kipppaterson.yml`
- Modify:
  `src/dbt/kipptaf/models/edplan/staging/stg_edplan__section_504_student_report.sql`
- Modify:
  `src/dbt/kipptaf/models/edplan/staging/properties/stg_edplan__section_504_student_report.yml`

**Interfaces:**

- Consumes: district relations
  `kippcamden_edplan.stg_edplan__section_504_student_report` and
  `kipppaterson_edplan.stg_edplan__section_504_student_report` (Task 2).

- [ ] **Step 1: Add the source tables.** In each regional sources file, add
      `stg_edplan__section_504_student_report` with `meta.dagster.group: edplan`
      and asset key
      `[<region>, edplan, stg_edplan__section_504_student_report]`, copied from
      `sources-kippnewark.yml`. Both files already carry the `staging` →
      `zz_stg_` schema branch.

- [ ] **Step 2: Extend the union and its description.** Add
      `source("kippcamden_edplan", …)` and `source("kipppaterson_edplan", …)` to
      `relations=[...]`. In the properties yml, replace "Newark is the only
      region today." with nothing; the first sentence already says "every region
      that loads it".

- [ ] **Step 3: Confirm the AutoComm case is unchanged**

Run:
`uv run dbt compile --select rpt_powerschool__autocomm_students --project-dir src/dbt/kipptaf 2>&1 | tail -n 3`
then
`grep -n "!= 'kippnewark'" src/dbt/kipptaf/target/compiled/kipptaf/models/extracts/powerschool/rpt_powerschool__autocomm_students.sql`
Expected: compile succeeds and the guard line is present. `git diff --stat`
shows no file under `extracts/`.

- [ ] **Step 4: Lint and commit**

Run:
`/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <the 4 files> </dev/null`
Expected: no findings.

```bash
git add -u
git commit -m "feat(dbt): union the Camden and Paterson 504 reports in kipptaf"
```

### Task 4: Seed staging, open the PR, pass CI

Each shared write below needs the user's go-ahead in the turn before it runs.

- [ ] **Step 1: Push and open the PR non-draft** with
      `.github/pull_request_template.md`, `Refs #6703`, and a Reviewer Notes
      line that Cube's `dim_student_504_status` gains Camden and Paterson rows,
      read from EdPlan, while PowerSchool's `is_504` stays unchanged until the
      AutoComm PRs. CI fails until Step 5; that is expected.

- [ ] **Step 2: Materialize both 504 assets in the branch deployment** with
      `mcp__dagster-plus__launch_asset_run` (deployment = the PR's branch
      deployment), one run per asset key from Task 1. Expected: both runs
      succeed, and each run's Avro schema check shows no extra fields. Files
      land under
      `gs://teamster-test/dagster/<region>/edplan/section_504_student_report/`.

- [ ] **Step 3: Stage the externals (shared write, per region, serially)**

Run:
`uv run dbt run-operation stage_external_sources --project-dir src/dbt/<region> --target staging --args "select: edplan.src_edplan__section_504_student_report" --vars '{cloud_storage_uri_base: gs://teamster-test/dagster/<region>, ext_full_refresh: true}'`
Expected: the external is created in `zz_stg_<region>_edplan`.

- [ ] **Step 4: Build the district staging model (shared write, per region)**

Run:
`uv run dbt build --select stg_edplan__section_504_student_report --project-dir src/dbt/<region> --target staging 2>&1 | tail -n 15`
Expected: model and its tests pass.

- [ ] **Step 5: Check the wrapper compiles against staging, then rerun CI**

Run:
`uv run dbt compile --select stg_edplan__section_504_student_report --project-dir src/dbt/kipptaf --target staging`
Expected: the compiled SQL lists columns from all 3 regional relations. Then
push an empty commit to trigger a fresh dbt Cloud CI build.

- [ ] **Step 6: CI green.** Watch the checks per `pr-ci-review`. Expected:
      `stg_edplan__section_504_student_report`,
      `int_students__section_504_plans`, and `dim_student_504_status` build, and
      their grain tests pass over 3 regions. If CI fails on a kipptaf model
      missing from `zz_stg_kipptaf`, follow _Single-PR cross-project workflow_
      in `src/dbt/kipptaf/CLAUDE.md` for that model only.

### Task 5: After merge

- [ ] **Step 1: Launch both 504 assets in prod right after the deploy lands**
      (`launch_asset_run`, one per region), before the next dbt tick. Expected:
      both succeed, then `stg_edplan__section_504_student_report` builds in both
      districts on the following tick.

- [ ] **Step 2: Point the staging externals back at prod files (shared write).**
      Rerun Task 4 Step 3 without the `cloud_storage_uri_base` override, so
      `zz_stg_<region>_edplan` reads prod's GCS prefix.

- [ ] **Step 3: Verify prod.** With the BigQuery MCP, count rows of
      `kipptaf_edplan.stg_edplan__section_504_student_report` by
      `_dbt_source_project`. Expected: 3 regions, each count close to that day's
      file (Camden about 340, Paterson about 77, Newark about 580). Post counts
      only, no row values.
