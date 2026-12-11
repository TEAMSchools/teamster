# Cube `contains_pii` tags — design

Issue: [#6538](https://github.com/TEAMSchools/teamster/issues/6538). Prior
design: [#3727](https://github.com/TEAMSchools/teamster/issues/3727) (first
comment).

## Intent

Every Cube dimension says whether it holds PII, with the same key dbt uses:
`meta.contains_pii: true|false`. dbt is the source of truth. A script copies the
dbt tags into Cube, and CI fails when a tag is missing or out of sync.

Three readers need the answer:

- The Cube MCP call record (#5613). It keeps a filter value in its long-lived
  log only when the member is tagged `contains_pii: false`. A `true` tag or a
  missing one masks the value. So a wrong `false` leaks values into the log; a
  wrong `true` only hides them.
- The model, which reads `/v1/meta`. A tagged member lets it warn before it
  returns student-level identifiers.
- Review. A PR that adds a Cube dimension or a mart column has to decide whether
  it is PII.

## Goals

- Every dimension in `src/cube/model/cubes/**` carries an explicit boolean
  `meta.contains_pii`.
- Every visible dimension in the compiled `/v1/meta` output carries it too,
  including members a view re-declares.
- Every measure carries it as well: `false` by rule for aggregates, by hand for
  the rest.
- Every column of a mart Cube reads carries an explicit dbt
  `config.meta.contains_pii: true|false`.
- The sync script reproduces every Cube tag from dbt with no diff.
- CI fails on a missing tag, an out-of-sync tag, or an untagged mart column.

## Non-goals

- Access policies, `member_masking`, and `mask` stay as they are. #3727's second
  pass (adding PII members to view `excludes`) is out.
- Measures do not take tags from dbt; they have no dbt column. Section 2 tags
  them by type instead.
- No dbt Cloud webhook automation (#3727's "still needed" section). The sync is
  developer-run; CI catches drift.
- No `name == sql` rule. #3727 required it; the sync matches on `sql:`, so the 7
  renamed dimensions (`regions.region_name` ← `name`, and others) need no
  rename.
- `src/cube/cube.test.js` and `access.test.js` stay out of CI in this change.

## Anti-goals

- A tag of `false` that nobody decided. An untagged dbt column never syncs as
  `false`; the sync fails instead.
- Two sources of truth. A Cube tag on a dimension that maps to dbt is always
  overwritten from dbt.

## What PII means here

Tiers 1 through 3 of the decision procedure in `.claude/rules/ferpa-pii.md`:

1. Direct identifiers: names, contact fields, `student_number`, state ids,
   employee numbers, birth dates.
2. Free text about a person.
3. Student-level education content: scores, attendance, grades, demographics
   (race, gender), IEP/504, EL status, program enrollment.

Tier 4 (surrogate keys such as `student_key`), tier 5 (aggregates), and tier 6
(reference data: dates, regions, locations, terms, courses) are `false`.

### Decision: directory-type student fields are `true`

On a student-grain mart, these are `true`:

- `grade_level`, `academic_year`, `graduation_year`, `year_in_network`
- `enrollment_status`, `is_retained_year`
- entry and exit dates, attendance dates, test dates, and the Cube time
  dimensions cast from them (`CAST(test_date_key AS TIMESTAMP)`)

Why: `.claude/rules/ferpa-pii.md` (_Directory information_) treats these as PII
until someone confirms KTAF's directory designation and opt-out handling. No one
has. A query can also single out a student with no name in it (one school, grade
12, retained, a specific entry date), which FERPA item (g) covers.

What it costs: the #5613 call log masks these filter values in its long-lived
line. The 30-day table keeps them, and the grader reads each call inside that
window, so grading is unaffected. The loss is value history older than 30 days:
a new detector cannot re-run on older calls, and long-term pre-aggregation
analysis loses the `dateRange` on a time dimension a fact owns.

What it does not cost: the same fields on the shared reference cubes stay
`false`. `dates_academic_year`, `dates_date_day`, `terms_*`,
`regions_region_name`, and `locations_location_name` are tier 6, so the year,
date, and school filters most queries use stay visible.

Revisit if Compliance confirms KTAF's directory designation. Flipping these to
`false` is then a dbt-only change plus a sync run.

### Decision: staff columns split by sensitivity

Staff data is outside FERPA but not outside policy, and tier 3 has no staff
version, so staff columns follow this split:

- `true`: names; the 8 members `access.js` gates behind `staff_pii_scope`
  (`personal_email`, `personal_cell_phone`, `birth_date`, `gender_identity`,
  `race`, `is_hispanic`, `status_reason`, and the rest of that list); employee
  numbers and other school-facing ids; account identifiers (`work_email`,
  `google_email`, `active_directory_username`); hire, rehire, and termination
  dates; worker and assignment status.
- `false`: job title, department, location, business unit, and reporting
  relationships other than names. These are staff-directory data, which the open
  `staff_directory` view already shows every resolved viewer.

Why: the `true` set is either contact data, HR-sensitive history, or already
gated by `staff_pii_scope`. A wrong `false` there sends HR detail into the
long-lived log. The `false` set is what staff-directory lookups filter on, and
masking it would hide the most common staff queries for no privacy gain.

A staff column that fits neither list defaults to `true`, and the PR body names
it.

## Facts the design rests on

Checked on `origin/main` at `629e159cc6`.

- View members inherit `meta` from their cube member through `prefix: true`,
  aliases, and `extends:`. Verified by compiling a marker tag with
  `src/cube/compile-meta.js`.
- A view member that sets its own `meta:` replaces the inherited object, it does
  not merge. 6 view members do this today, all to set `ai_context`: `full_name`
  twice in `student_assessment_scores_view`, `grade_band` in 3 views, and
  `is_foundations`. Without action, each drops the tag.
- No view defines its own `dimensions:`.
- There are 249 cube dimensions across 25 cubes with a `sql_table:`. 216 point
  straight at a dbt column; 33 are SQL expressions. The 6 staff role cubes
  (`staff_manager` and siblings) use `extends: staff` and define no dimensions.
- Every expression reads named columns: `{CUBE}.col`, a bare `col`, or
  `{other_cube.member}`. Examples: `CAST(birth_date AS TIMESTAMP)`,
  `CASE {student_assessments.bucket_subject} WHEN 'Reading' THEN {student_subjects_annual_ela.is_prior_year_low_25} ...`.
- `scripts/sync_cube_descriptions.py` reads dbt properties YAML, not
  `manifest.json`. `contains_pii` lives in that YAML, so no `dbt parse` is
  needed.
- The dbt tag form is column-level `config.meta.contains_pii`. Only `true` tags
  exist today; 18 of the 216 direct columns carry one.
- No GitHub workflow runs `tests/cube/test_cube_schema.py` or
  `tests/test_sync_cube_descriptions.py`. The schema tests pass today (18 pass,
  2 skip without `src/cube/node_modules`). The sync tests need `ruamel.yaml`.

## Approaches considered

- A. dbt tags only `true`; the sync writes `false` for an untagged column. Small
  dbt diff, matches today's convention. Rejected: a PII column added to a mart
  later without a tag syncs to `false` silently, and #5613 logs its values.
- B. Every column of a Cube-read mart carries an explicit dbt tag; the sync
  fails on an untagged column. About 216 tag lines across the mart properties
  files. Chosen: the decision is made where the column is created, which is
  "missing never counts as `false`" applied one layer earlier.

Also settled in conversation: extend the existing sync script rather than write
a new one; derive expression tags rather than hand-tag them; put the checks in
`tests/cube/` under a new workflow job.

## Design

### 1. Tag the dbt marts

For each mart named in a cube's `sql_table:` (25 cubes, about 22 distinct
marts), give every column `config.meta.contains_pii: true` or `false` by the
tiers above. Columns Cube does not read get tags too: the rule is per mart, so a
column Cube starts reading later is already decided.

The tags on `dim_staff`, `dim_student_section_enrollments`, and
`fct_assessment_scores_enrollment_scoped` start from zero; `dim_staff` holds
`birth_date`, `personal_email`, `personal_cell_phone`, and names.

### 2. Extend `scripts/sync_cube_descriptions.py`

Keep the name and the description behavior. Add a PII pass that, per cube file:

- Direct dimension (`sql:` resolves to one column): write that column's dbt tag.
  The dbt tag always wins over an existing Cube tag.
- Expression dimension: collect the columns it reads: `{CUBE}.col`, bare
  identifiers that match a column of the cube's mart, and `{cube.member}`
  references resolved to that member's tag. Tag `true` if any is `true`, `false`
  if all are `false`. Resolve cross-cube references after direct dimensions, so
  order does not matter; a cycle is an error.
- Expression with no resolvable reference: leave it alone. It needs a hand tag,
  and the check in section 4 fails until it has one.
- Untagged dbt column referenced by any dimension: error, naming the mart and
  column. The script does not write `false`.

Measures, per cube file:

- Aggregate measure (type `count`, `count_distinct`, `count_distinct_approx`,
  `sum`, `avg`, `min`, `max`, or `number`): write `false`. It is a value over a
  group (tier 5 in `.claude/rules/ferpa-pii.md`). When a query shows one
  person's value, a dimension in that query did it, and that dimension is
  tagged. The explicit `false` lets #5613 keep a measure's filter threshold
  (`count_students > 10`) in its long-lived line.
- Measure of type `string`, `time`, or `boolean`: leave it alone. These types
  can return a raw value (a measure that concatenates names, say), so each needs
  a hand tag, and section 4 fails without one. Today that is 1 tag:
  `student_assessment_scores.grade_goal_status: false`, which labels a group as
  above or below its goal.

Then, per view file: for each `includes` entry that sets its own `meta:`, write
`contains_pii` equal to the source cube member's tag.

The tag goes inside the member's `meta:` mapping, next to `ai_context` when one
exists; create the mapping when absent. Round-trip with `ruamel.yaml` as the
description pass does, so comments and order survive. `--check` exits non-zero
when any file would change, as today.

### 3. Hand tags

Only expressions with no resolvable column, and measures of type `string`,
`time`, or `boolean`, need one. A hand tag carries a YAML comment saying why,
per `.claude/rules/comments.md`.

### 4. Checks, in `tests/cube/`

New file `tests/cube/test_cube_pii_tags.py`:

- Every cube dimension has a boolean `meta.contains_pii`.
- Every column of every Cube-read mart has a boolean dbt tag.
- The sync script's `--check` passes.
- Every cube measure has a boolean `meta.contains_pii`. Aggregates get theirs
  from the sync; a `string`, `time`, or `boolean` measure needs a hand tag, so
  adding one forces a decision.
- Every `staff_pii_scope` member in `access.js` is `true` on the `staff` cube.
  Reuse `_staff_pii_scoped_members()` from `test_cube_schema.py`.
- Every visible dimension in the `compile-meta.js` output has a boolean
  `meta.contains_pii`. This is what the MCP server sees, and it catches a view
  override that drops the tag. It skips without `node_modules`, as the existing
  compile test does.

Extend `tests/test_sync_cube_descriptions.py` with unit cases: direct tag,
dbt-wins overwrite, expression derivation (true, false, cross-cube), the
untagged-column error, and the view-override write.

### 5. CI

New workflow `.github/workflows/cube-model-check.yaml`, on pull requests that
touch:

- `src/cube/model/**`, `src/cube/access.js`, `src/cube/compile-meta.js`
- `src/dbt/kipptaf/models/marts/**/properties/*.yml`
- `scripts/sync_cube_descriptions.py`
- `tests/cube/**`, `tests/test_sync_cube_descriptions.py`
- the workflow file itself

Steps: `npm ci` in `src/cube`, then
`uv run --with ruamel.yaml pytest tests/cube/test_cube_schema.py tests/cube/test_cube_pii_tags.py tests/test_sync_cube_descriptions.py -q`.
Name the files: the rest of `tests/cube/` loads `src/cube/mcp/server.py`, whose
dependencies are not in `pyproject.toml`. This also puts the existing
`test_cube_schema.py` checks in CI for the first time; they pass today.
(Builder's call, recorded.)

### 6. Docs

- `.claude/rules/cube-authoring.md`: a new dimension needs `contains_pii`; run
  the sync after adding a dimension or a mart column.
- `.claude/rules/ferpa-pii.md`, _Repo conventions that follow_: a mart Cube
  reads tags every column `true` or `false`.

## Calls made in writing this, not yet confirmed by anyone else

- Keep the script name `sync_cube_descriptions.py` though it now syncs tags too;
  a rename touches docs and tests for no behavior change.
- Tag every column of a Cube-read mart, not only the columns Cube reads.
- Expression tags are derived ("`true` if any column read is `true`") rather
  than hand-set, so they stay in sync when a dbt tag changes.
- The checks live in a new `tests/cube/test_cube_pii_tags.py` and a new
  workflow, not in `pytest.yaml`, whose path filter serves other jobs.

## Left to the builder

- Whether a column-level `config.meta` edit marks a mart `state:modified` in dbt
  Cloud CI. If it does, CI rebuilds every tagged mart and its descendants. Check
  with `dbt ls --select state:modified` against the prod manifest before
  pushing. If the cost is high, splitting dbt tags into their own PR is fine.
- Per-column calls inside the tiers. Record a `true` or `false` that is not
  obvious from the column name in the PR body (column names only, no values).
- Test file layout within `tests/cube/`.

## Done when

- Every dimension and measure in `src/cube/model/` carries `meta.contains_pii`.
- Every column of every Cube-read mart carries a dbt tag.
- `uv run --with ruamel.yaml scripts/sync_cube_descriptions.py --check` exits 0.
- The new workflow runs on the PR and passes, and fails on a branch commit that
  removes one tag (checked once, then reverted).

## Revision 2026-12-01: view overrides serve `containsPii`

Found while planning. Cube camelCases the `meta` keys of a view `includes`
override, but not of a cube member. A tag on a cube member reaches `/v1/meta` as
`contains_pii`; the same tag on a view override reaches it as `containsPii`.
`src/cube/mcp/server.py` already tells the model `ai_context` arrives as
`aiContext` on some view members, for the same reason.

Decision: the sync still writes `contains_pii` onto the 6 view overrides (the
YAML key stays snake_case, like `ai_context`). Readers of `/v1/meta` accept
either spelling: `meta.get("contains_pii", meta.get("containsPii"))`.

- The compiled-meta check in section 4 accepts either key.
- #5613's tag reader must accept either key, or those 6 members always mask.
  Raised on #5613.

Rejected: removing the 6 overrides so the members inherit the cube's `meta`.
That loses the view-specific `ai_context` text.

## Revision 2026-12-02: review decisions

Decided while answering review on the PR.

- Person keys are `true`. On a mart Cube reads, a surrogate key that identifies
  a student or staff member, or one of their records, is tagged `true`:
  `student_key`, `staff_key`, every `*_staff_key`, and the row keys of student
  facts and of staff reporting-period and work-history rows. Reference keys
  (location, region, term, course, section, assessment, goal) stay `false`.
  Their hash values would otherwise persist in the Cube MCP call log.
- A hand `true` stands. An expression dimension tagged `true` by hand keeps it
  even when every reference resolves `false`, since a combination of non-PII
  columns can identify a person. A hand `false` is still overwritten by a
  derived `true`.
- `min` and `max` are not aggregates. Over a string or date they return one
  row's value, so a `min` or `max` measure is tagged like an expression
  dimension, from what its `sql:` reads.
- A member defined on an `extends:` cube reads its parent's mart, so it takes
  that mart's dbt tag and fails the same way when the column is untagged.
