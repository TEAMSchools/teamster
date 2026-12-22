---
paths:
  - "**/src/cube/model/**"
  - "**/src/cube/*.js"
---

# Cube authoring

Loads on the first read of a Cube model file or `cube.js` / `access.js`. Layout,
MCP access, and operational notes stay in `src/cube/CLAUDE.md`; local testing
and diagnostics are in the `cube-ops` skill.

## Authoring conventions

- **Cubes private, views public.** Every cube YAML gets `public: false` at the
  cube level. Dimensions/measures use `public: true` only when meant to be
  exposed via a view. Never flip a cube to `public: true`.
- **Transformation lives in dbt, not cube. A cube's `sql:` / `sql_table:` reads
  exactly ONE dbt model — never a `JOIN`, subquery, CTE, or `SELECT t.*`.**
  Multi-table joins, window functions, and derived grains (SCD2
  period-intersection / status spines) belong in a dbt mart. To surface columns
  from a second table on a view, give that table its own cube (`public: false`,
  exposing only the needed dimensions) and bring them in with a **Cube join**
  keyed on the shared grain — never inline the join in a cube `sql:`.
  `SELECT t.*` is separately forbidden: it silently breaks the moment the base
  model gains a same-named column. The Cube custom-calendar **range-join
  recipe** (`BETWEEN` / `>=`) applies only to a _join's_ `sql:` predicate — it
  is NOT a license for a `JOIN` inside a cube-body `sql:`. SCD2
  period-intersection grains are dbt marts read via `sql_table:`.
- **Naming.** Cube `name:` always matches its filename, and neither carries the
  warehouse `dim_`/`fct_` prefix — the file `conformed/dates.yml` defines
  `name: dates` reading `sql_table: kipptaf_marts.dim_dates`. **Domain-prefix
  rule:** student-domain cubes start with `student`
  (`student_attendance_enrollment_daily`,
  `student_attendance_enrollment_periods`, `student_school_enrollments`,
  `students`); staff-domain cubes start with `staff`. Naming is organizational
  only; access comes from each view's `access_policy`. Conformed dims (`dates`,
  `locations`, `regions`, `terms`, `school_calendars`) are deliberately
  unprefixed — they carry no domain access tier. Student views are single,
  collapsed views named `<domain>_view`
  (`student_attendance_enrollment_daily_view`,
  `student_attendance_enrollment_periods_view`,
  `student_section_enrollments_view`, `student_assessment_scores_view`) — a view
  can't share a bare name with its same-domain cube, hence the `_view` suffix.
  Staff views keep the `<domain>_<grain>` pattern (`staff_directory`,
  `staff_pii`) since that split is a genuine access tier, not a grain
  distinction (see View access policies below). `sql_table` always points at
  `kipptaf_marts.<table>` (the warehouse table keeps its `dim_`/`fct_` prefix) —
  cubes never read district datasets directly.
- **`count_students` names the enrollment headcount only.** A new measure that
  counts any other set of students is named for that set
  (`count_students_with_attendance`), and its description says how it differs.
- **Joins use cube-reference syntax** (`{students.col} = {CUBE}.col`), not raw
  identifiers. Dim joins from facts set `relationship: many_to_one`.
- **Range/non-equi join predicates** (`BETWEEN`, `>=`) are valid in a join
  `sql:` (Cube custom-calendar recipe). `many_to_one` fan-trap protection trusts
  your declared `relationship` + `primary_key`, so any non-overlap invariant the
  join relies on must be test-enforced upstream in dbt.
- **Bound a range join's input, not its ON clause.** Cube emits every join as a
  `LEFT JOIN`, and BigQuery does not push an ON-clause bound into the joined
  side of a range join, so it scans every `dim_dates` row. Bound the input with
  a cube that `extends` the join-less target and sets
  `sql: SELECT * FROM <mart> WHERE <bound>`
  (`staff/staff_work_history_dates.yml`). That filtered single-table select is
  the one exception to the rule above: it reads 1 model, and its `*` cannot
  collide. Never bound with a floor that only today's data satisfies.
- **Join on keys and readable columns**, never a hard-coded hash literal. A role
  cube over 1 slice of a fact joins on its key columns plus a readable literal
  (`{CUBE}.discipline = 'ELA'`), not on a precomputed surrogate-key value.
- **Avoid diamond paths.** Two join paths to the same dim → resolve to one
  canonical path. Reach deeper dims by traversing the FK chain (e.g.
  `student_attendance_enrollment_daily` reaches `locations` only via
  `student_school_enrollments.locations`, never directly — no second join).
  Alternative resolutions: a compound join on the canonical path (see
  `student_attendance_enrollment_daily.yml` → `school_calendars`), or a
  degenerate FK with no declared join. Comment the choice.
- **Second join to an already-role-played mart → fresh `sql_table` cube, not
  `extends`.** To add a SECOND, differently-filtered join to a mart another cube
  already reaches (e.g. a stint cube reaching "the current homeroom section" of
  `dim_student_section_enrollments`), define a fresh `public: false`
  `sql_table:` cube — NOT `extends` the existing one. `extends` inherits the
  base's joins, forming a cycle with the new reverse join.
- **Time dimensions** must cast to `TIMESTAMP` in the dim's `sql:` — but never
  reference a time dimension in a join `sql:`. Cube substitutes the
  query-timezone conversion (`convertTz`) into join predicates, so
  `{dates.date_day} = CAST({CUBE}.date_key AS TIMESTAMP)` matches zero rows
  under any non-UTC query timezone. Join on raw DATE keys instead
  (`{dates.date_key} = {CUBE}.date_key`). A bare `DATE` column is NOT an
  alternative to the cast: Cube always emits `TIMESTAMP` literals, so a
  `type: time` dimension over an uncast DATE fails with
  `No matching signature for operator >= for argument types: DATE, TIMESTAMP`.
- **Qualify the column with `{CUBE}` in any expression-bodied dimension whose
  column name also exists on a joined cube.** Cube auto-qualifies a scalar
  `sql: <column>` but NOT an expression. Filtering (not grouping) on such a
  member fails with `Column name … is ambiguous`, so test filters.
- **A date filter routed through the `dates` join cannot prune a partitioned
  fact.** `dates_date_day` compiles to a predicate on `dim_dates`
  (`dates.date_timestamp >= TIMESTAMP(?)`), and BigQuery cannot prune a fact's
  partitions from a predicate on a joined table — so partitioning a mart is a
  **no-op** unless the view also exposes a fact-side time dimension and its
  description routes single-date and range filters there.
  `fct_student_attendance_enrollment_daily` is
  `PARTITION BY DATE_TRUNC(date_key, MONTH)` and
  `student_attendance_enrollment_daily.attendance_date` is that member. A `CAST`
  around the partitioning column does NOT block pruning. Keep the `dates_*`
  members for grouping and for academic-year / month / week-of questions, where
  they are the only path.
- **Every dimension and measure carries `meta.contains_pii`.** After adding a
  dimension or a mart column, run
  `uv run scripts/sync_cube_descriptions.py [--check]` (`--check` reports drift
  without writing) to write it. A view override serves it as `containsPii`. A
  `string`, `time`, or `boolean` measure, or an expression that reads no column,
  needs a hand `contains_pii` with a one-line YAML comment saying why; the sync
  does not write it. An expression dimension or `min`/`max` measure takes `true`
  from anything it reads that is `true`; a hand `true` on one stands even when
  everything it reads is `false`, so set it when a combination of non-PII
  columns identifies a person. A member defined on an `extends:` cube takes its
  tag from the parent's mart.
- **Hidden helper measures** prefix with `_` and set `public: false` (see
  `_count_tier_1_2` on `student_attendance_enrollment_periods`).
- **`description:` says what a member is; `meta.ai_context:` says how to use
  it.** `meta.folders` is the only key Cube Cloud renders, but every `meta.*`
  key reaches the model, because our MCP server returns each cube's `/meta`
  entry unchanged. Use `ai_context` for usage guidance, including synonyms and
  acronyms; do not invent other keys. The one other key is `validation` on a
  measure: cube-match's verdict (`state`, `checked_on`, `dashboards`,
  `sql_fingerprints`, `mart_fingerprint`). Only cube-match writes it; never edit
  it by hand. A change to the measure's SQL or its mart's `.sql` fails
  `test_validated_measures_rest_on_current_sql` until
  `uv run python -m scripts.cube_match reset` sets it back to `in_progress`;
  commit that with the change. Cube truncates `ai_context` past 2,000 characters
  for its own hosted agent. Whether `/meta` truncates it is untested, so
  `tests/cube/test_cube_schema.py` enforces the cap. Our MCP server, REST
  clients and Cube Cloud's hosted agent read `ai_context`; the SQL API serves
  `description` alone, as Postgres column comments.
- **When you write or change a one-column member's description, twin it.** A
  one-column member's `sql:` is `<column>` or `` {CUBE}.`<column>` ``. Make its
  `description:` identical to that dbt column's `description:` and register the
  pair in `TWINS` in `tests/cube/test_cube_schema.py`, which fails on any
  difference. Many older members are not twinned yet; leave them until you edit
  them. Edit both sides together, run `npm ci` in `src/cube` once, then run
  `uv run pytest tests/cube/` and check that nothing skipped: without
  `node_modules` the compile test skips silently. The `cube-model-check`
  workflow runs `test_cube_schema.py` on PRs. dbt-only engineering notes
  (lineage, hash roles) go in YAML comments beside the dbt column.
- **Where a new fact goes.** Work down the list and stop at the first match: (1)
  a point-in-time number: delete it or say it qualitatively; (2) process or
  unratified policy: the project-knowledge markdown, and Cube may say only that
  the decision is open; (3) derivable live (coverage): delete the specifics; (4)
  holds for every view (query mechanics): the `load` or `meta` docstring; (5)
  about reading the answer and not tied to one member: the view's `ai_context`;
  (6) a definition: the member's `description:`; (7) an instruction: the
  member's `ai_context`. When 6 and 7 both fit, ask whether the sentence is true
  and useful against the raw dbt column: if so, `description:`; if it depends on
  Cube or tells the agent what to do, `ai_context`. Register each moved fact's
  key phrase in `PHRASES` in `tests/cube/test_cube_schema.py`.
- **View-specific guidance on a shared member goes in a view override.** Give
  the include an object form (`- name: <member>` with a `meta:` block). The
  override replaces the member's whole `meta` in that view only, and REST
  `/meta` returns it as `aiContext`, not `ai_context`. If the cube member also
  carries an `ai_context`, the override must restate it; a schema test fails
  otherwise.
- **A `description:` states what the member means, never what a member used to
  be.** Where to go instead is usage guidance, so it goes in `ai_context`. These
  strings reach the chat agent and analysts through `/v1/meta`, so a reference
  to a deleted member sends a caller at nothing; deleting a member means
  deleting every description that names it, not annotating them as retired.
  After a member removal, `grep -rn '<member>' model/` and clear every hit,
  including the ones in prose.
- **Measure grain: query-time vs pre-agg.** At query time Cube recomputes every
  measure fresh at the requested grain — including `count_distinct` (a valid
  distinct count at any grain). A description's "non-additive" note is a
  **pre-aggregation rollup** property, NOT a query-time-grain hazard; don't let
  it read as "unsafe to drop a dimension." The real drop-a-dimension trap is
  **semantic**: measures that recompute mathematically but are meaningful only
  within a comparable scope (`avg_scale_score` / `avg_percent_correct` pooled
  across incompatible assessment sources). Give such scope-bound measures a
  leading `Grain: ... meaningful only within {scope} ... silent-failure trap`
  clause in `description:`. This is a review-checked convention.
- **Folders group dimensions only.** Cube Cloud separates measures natively;
  don't list measures under `members:`.
- **Folder member naming.** Bare for top-cube members; `<prefix>_<member>` for
  `prefix: true` joins, where `<prefix>` is the last `join_path` segment — so
  `regions_region_name` for
  `student_attendance_enrollment_daily.student_school_enrollments.locations.regions`.
- **Branch schema validation is manual.** Cube Cloud Staging Environments don't
  auto-create from pushes. Open Cube Cloud → Data Model → Dev Mode → add branch
  by name to spin up a per-branch staging instance.
- **Partitioned pre-aggregations need explicit `build_range_start` /
  `build_range_end`.** Without them Cube derives the range from the
  `time_dimension` min/max — and a `dates.date_day` anchor routes through
  `dim_dates` (its last row is the 9999-12-31 open end date), so the refresh
  worker enumerates thousands of empty yearly partitions on the post-merge prod
  redeploy. Bound to real data, and end the range at the latest date a row can
  carry, not `CURRENT_DATE`: rows past the end are missing from every query the
  rollup serves, with no fallback to the fact. A refresh-key window must reach
  the same end, or future partitions never rebuild. Cube rebuilds a changed
  pre-agg on merge to `main`, so validate the build stays bounded on a branch
  staging deployment FIRST — confirm the partition count via `JOBS_BY_PROJECT`
  for `cube-cloud@teamster-332318`.
- **Measure Cube's own overhead before proposing a pre-aggregation.** Cube's
  per-query overhead usually exceeds BigQuery time, so a pre-agg saves little.
  Also check additivity first: `count_distinct` is non-additive as a **rollup**
  property, so a day-grain rollup serves day-grain queries and cannot
  reaggregate to month or year — you would need one pre-agg per grain, or
  `count_distinct_approx` (HLL, wrong for a reported headcount). Partitioning
  the underlying mart is usually the cheaper win; see the partition-pruning rule
  under Authoring conventions.
- **Do not add a custom granularity for academic-year buckets.** Use the
  `academic_year` dimension: July bucketing already lives in `dim_dates`, and an
  `offset` granularity costs more slot time for the same answer. `origin` is
  silently ignored and buckets on the calendar year.
- **Before pushing a change to `src/cube/model/`, run
  `uv run pytest tests/cube/test_cube_dry_run.py`.** It compiles every public
  multi-stage measure (alone, beside `count_students`, and split by `is_iep`)
  and dry-runs it in BigQuery with your own Google Cloud login, so a "query is
  too complex" failure shows before merge. No workflow runs it. After a dbt
  change to a mart Cube reads, see the marts pre-merge checklist in
  `src/dbt/kipptaf/models/marts/CLAUDE.md`.

## View access policies

Views own access entirely via `access_policy:` — RLS is Cube-native and
declarative, not injected server-side; `cube.js` carries none of it (see
`cube.js` security model below). Each policy matches one scope-specific group
emitted by `access.buildGroups`; a viewer holds exactly one group per domain
axis, so exactly one policy per view is ever active — no AND/OR combination to
reason about.

- **Student views are single, collapsed views** (names under _Naming_ above) —
  each exposes both row-level identifiers and aggregate-breakdown dimensions on
  the same view; there is no separate detail/summary pair. **One flat `student`
  policy**, `row_level` on
  `abbreviation IN { securityContext.allowed_student_abbreviations }` (the
  view's own flat member name — `locations_abbreviation` on three of the four;
  bare `abbreviation` on `student_assessment_scores_view`, whose `locations`
  join is unprefixed). `member_level: { includes: "*" }` — any viewer holding
  the `student` group sees every field on every student view, including PII.
  `allowed_student_abbreviations` is precomputed server-side
  (`resolveAccess`/`unionAdditionalGrants` in `src/cube/access.js`): the
  viewer's base `student_location_scope` resolved to an abbreviation set via
  `computeAllowedAbbreviations`, UNIONED with every
  `dim_staff_cube_access.additional_location_grants` element that has
  `includes_student_data` true. An empty array → no `student` group emitted →
  default-deny (zero rows) — same empty-array guard as `staff-pii-*` below (Cube
  hard-errors on `equals []` rather than compiling to zero rows). Keep it one
  array-based policy: a per-tier group can express only "my whole
  region/network," never "my region plus one specific other school," which
  individual-exception grants require.
  - **A `region` scope expands against the viewer's EMPLOYING legal entity**
    (`dim_staff_cube_access.legal_entity_region_key`), never their desk's
    region. FERPA binds student records to the employing LEA, and region maps
    1:1 to legal entity, so the value is still a region key.
  - **A KTAF employee is always network-scoped on student data.** KTAF's own
    legal entity enrolls no students and its staff sit in per-city office rooms,
    so a role-mapped `region` or `school` scope would resolve to an empty
    allow-list and deny outright. `dim_staff_cube_access` resolves any granted
    KTAF scope to `network`; a KTAF viewer mapped to `none` stays `none`.
- **Staff views are split.** `staff_directory` (roster/employment/work-contact
  fields — no personal or sensitive data) has one open block:
  `member_level: { includes: "*" }` under `staff-directory`, no `row_level` —
  every employee gets this group, and a non-employee grantee gets it only when a
  grant of theirs reached the staff axis. `staff_pii` (the seven sensitive
  fields — `personal_email`, `personal_cell_phone`, `birth_date`,
  `gender_identity`, `race`, `is_hispanic`, `status_reason` — plus the
  identity/remit keys needed to filter on) has one policy per `staff_pii_scope`:
  `staff-pii-all_in_scope` (`locations_abbreviation` ∩ `department_group`
  remit), `staff-pii-teaching_staff` (that remit +
  `job_function_code IN ('TEACH', 'TIR')`), `staff-pii-reporting_chain`
  (`staff_key IN reportee_staff_keys`),
  `staff-pii-reporting_chain_or_below_rank` (OR of the remit-plus-rank check and
  the chain-IN check). The location∩department remit is precomputed server-side
  into `securityContext.allowed_abbreviations` / `allowed_department_groups` —
  domain-agnostic, reused as-is when comp/observations/benefits views are built.
  `tests/cube/test_cube_schema.py` checks that every `staff_pii_scope` member in
  `access.js` is exposed only behind `staff-pii-*` groups.
- **No demographic-aggregate view, and no demographic fields on
  `staff_directory`,** until
  [#4237](https://github.com/TEAMSchools/teamster/issues/4237) (small-cell
  suppression) ships.
- **Forward-compatible staff tiers**: `staff-compensation`,
  `staff-observations`, `staff-benefits` are emitted by `buildGroups` when the
  corresponding `*_scope` column is non-`none`, but no view has an
  `access_policy` block for them yet. Wire them when those cubes/views are
  built.

**Authoring rule — `row_level.filters[].member` is a flat view-member name, not
a cube-qualified path.** A path (`locations.abbreviation`) fails to compile:
"Paths aren't allowed in the accessPolicy policy." The exposed name follows the
`prefix:` setting on the `includes:` block that surfaces it: `prefix: true` →
`<lastJoinPathSegment>_<member>` (e.g. `locations_abbreviation`,
`locations_region_key`); `prefix: false` → bare (`department_group`,
`staff_key`, `job_function_code`, `job_function_level`, and — in the student
assessment views, which join `locations` unprefixed — bare
`abbreviation`/`region_key`). Check the view's own `includes:` blocks for the
`prefix:` setting before writing a filter; don't assume it matches another view.

**Interpolation forms.** An array value (`IN`) uses the UNBRACKETED string form:
`values: "{ securityContext.allowed_abbreviations }"`. A single scalar uses the
bracketed form: `values: ["{ securityContext.region_key }"]`.
`operator: equals` + array value compiles to SQL `IN`. An **empty** array does
NOT compile to `IN ()`/zero rows — Cube (Tesseract) throws "Values required for
filter" and fails the query (fail-closed, but a hard error, not a clean deny).
`access.buildGroups` therefore does not emit a staff-pii group whose remit/chain
array resolved empty, so such a viewer takes the no-group default-deny path
instead of hitting that error.

**Scope selection is group-based, not `conditions.if`-based.** `conditions.if`
only compiles a bare truthy reference (`if: "{ userAttributes.x }"`) — a `==`
comparison does not compile. That's why `buildGroups` emits one scope-specific
group per enum value instead of a single group gated by a `conditions.if`
branch.

When adding a sensitive staff field, decide PII status per
`.claude/rules/ferpa-pii.md`. If PII, or a sensitive HR field that is not an
identifier (`status_reason`; `staff_pii` is an access tier, not a FERPA
category), add it to `staff_pii.yml` (not `staff_directory.yml`) and wire its
per-field scope in `access.js`'s `STAFF_SENSITIVE_SCOPE_BY_MEMBER`. Student
views have no PII split — the `student` group sees every field.

## `cube.js` security model

Default-deny, HR-derived, group-driven. Read [`cube.js`](cube.js) and
[`access.js`](access.js) before modifying. All pure access helpers live in
`access.js` (unit-tested). `identity.js` owns the identity read and takes the
access-table dataset as an argument; `cube.js` owns the BigQuery client,
caching, and the two auth hooks, and always passes `kipptaf_marts`. Never make
that dataset configurable at runtime: `zz_` dev copies are developer-writable,
so a redirect would let anyone grant themselves access. RLS itself lives
entirely in per-view `access_policy` (see View access policies above). `cube.js`
exports exactly `driverFactory`, `contextToGroups`, `checkAuth`, `checkSqlAuth`,
and `canSwitchSqlUser`.

- **`resolveAccess(email)`** is the shared identity-resolution function, called
  from both auth hooks below (not from `contextToGroups`). It reads one row from
  `dim_staff_cube_access` (per-field scope enums) plus the caller's transitive
  reportees from `dim_staff_reporting_chain`, loads the global "universes"
  (`loadUniverses`: every location abbreviation+region, every distinct
  `department_group`), computes `allowed_abbreviations` /
  `allowed_department_groups` via `access.computeAllowedAbbreviations` /
  `computeAllowedDepartmentGroups`, and returns
  `access.buildSecurityContext(...)`. Per-email cache and the global universe
  cache both expire at next midnight ET. Wrapped in try/catch — any BigQuery
  error fails closed to an empty (default-deny) context rather than throwing.
- **`checkAuth` (REST/MCP)** receives the RAW bearer token STRING — a custom
  `checkAuth` replaces Cube's default JWT verify+decode. It verifies the HS256
  signature against `CUBEJS_API_SECRET` itself, reads the `email` claim, and
  sets `req.securityContext = await resolveAccess(email)`. An invalid token →
  `jwt.verify` throws → Cube rejects the request with a 403; no `Authorization`
  header is a 401. **It runs in developer mode too**, so the local REST
  Playground resolves a pasted `{"email": ...}`; do not assume
  `CUBEJS_DEV_MODE=false` is needed. `jwt.verify` also enforces `maxAge: "12h"`
  derived from `iat`, which rejects a stale cached Playground token and any
  token with no `iat` at all. Cube Cloud's `iss: "cubecloud"` context never
  reaches `jwt.verify` — it bypasses `checkAuth` entirely and is handled in
  `contextToGroups`. **Every 403 names the failed check** via
  `jwtRejectionReason` (too-old-from-`iat` with the re-mint step / expired past
  `exp` / bad signature pointing at this deployment's `CUBEJS_API_SECRET` /
  missing `iat`). Keep them distinguishable.
- **`checkSqlAuth` (SQL API)** returns
  `{ password: process.env.CUBEJS_SQL_PASSWORD, securityContext }` — Cube
  validates the presented password against the RETURNED one, so returning `null`
  rejects every connection. Identity is resolved from the connecting `user` (or
  `CUBE_SQL_DEV_EMAIL` when `CUBEJS_DEV_MODE=true`); the presented `password` is
  not compared and is absent entirely on `SET USER` re-auth flows.
- **`contextToGroups` owns the Cube Cloud path.** Cube Cloud bypasses
  `checkAuth` and injects
  `{ cubeCloud: { username, groups, roles, userAttributes, meta, userCredentials }, iss: "cubecloud", exp }`
  with no top-level `email` (observed on 1.7.14; re-check after upgrades), so
  this hook re-derives the context from `cubeCloud.username` and **overwrites**
  it. **Cube Cloud MERGES a pasted Security Context into the TOP LEVEL**, so
  every top-level value there is caller-supplied. Never reintroduce a
  `!securityContext.groups` guard here — that guard IS the bypass. The branch
  gates on the presence of the top-level `cubeCloud` key, not on
  `cubeCloud.username` being truthy: a REST/MCP context (no `cubeCloud` key at
  all) skips the block entirely and is passed through untouched, since
  `checkAuth` already resolved it. A Cube Cloud request (`cubeCloud` key
  present) whose `username` is missing still enters the block and resolves to
  the empty default-deny context via `resolveAccess` — a missing `username` is a
  DENY, not a pass-through.
- **Gating on the `cubeCloud` key assumes a paste cannot REPLACE that key.**
  Cube Cloud merges as `{...paste, cubeCloud: realBlock}` (a pasted `cubeCloud`,
  even null, is overwritten). This is closed-source behavior, so re-confirm
  after a Cube Cloud upgrade.
- **Every securityContext field a policy interpolates MUST be returned by
  `access.buildSecurityContext`.** This is what makes the overwrite above a
  COMPLETE one, and it is the load-bearing assumption of the paste fix — not a
  style preference. Add a policy-read field anywhere else (computed in a hook,
  spread in from elsewhere) and `Object.assign` will not overwrite a pasted
  value for it, reopening the Cube Cloud paste vector for that field alone,
  silently and only on that surface. When adding a `row_level` filter that
  interpolates a new `securityContext.*` value, add the field to
  `buildSecurityContext`'s return in the same change.
- **Emulation gate, both surfaces**: caller is the signed `email` claim on
  REST/MCP and `cubeCloud.username` on Cube Cloud; target is `act_as` on REST
  and a pasted top-level `email` (mirrored at `cubeCloud.userAttributes.email`)
  on Cube Cloud. `access.resolveEmulationTarget` decides, from the caller's
  identity only, so a non-impersonator's target is ignored and they keep their
  own scope. Impersonators come from `CUBE_IMPERSONATORS`; unset means emulation
  is inert. Each real emulation logs one `cube_emulation` line (identities
  only). Case is preserved on the resolved email — `resolveAccess` matches
  `google_email` exactly and keys its cache on the raw string.
- **`CUBE_IMPERSONATORS` is a deployment control, not a local one.** Read from
  the environment per request, so nothing is committed to enable it. Locally it
  is self-asserted (the dotenv file is the developer's own) and grants nothing
  they could not already query directly, since running the server needs ADC
  access to `kipptaf_marts`. It only bites on Cube Cloud. **Selection rule:**
  prefer callers whose own scope already covers anything they could emulate
  (`network` student scope + `all_in_scope` staff PII) — for them emulation is a
  viewport change, not a grant. Anyone narrower gains real access and needs its
  own decision. Those emails are PII: deployment config only, never a commit.
- **Group taxonomy (`access.buildGroups`)**: `student`, `staff-directory`,
  `staff-pii-<staff_pii_scope>`, and the forward-compat staff tiers, each listed
  under _View access policies_. `none` on any axis → no group for that axis →
  default-deny on the views gated by it.
- **A field-level grant blocks, it does not strip.** Cube's `member_level` can
  grant a group a subset of a view's members, and members union across all of a
  viewer's groups. A query that names a member none of the viewer's groups grant
  fails as a whole (`You requested hidden member` with auth on, 0 rows in dev
  mode); Cube does not drop that column and return the rest. So a Tableau
  workbook that names a field outside a narrower audience's grant breaks for
  that audience. Every view here uses `includes: "*"` and keeps gated fields in
  their own view (`staff_directory` vs `staff_pii`), so a workbook built on a
  view works for everyone who can open it. A per-field grant on a mixed view,
  such as an aggregates-only group on a view that also carries student
  identifiers, is possible; its workbooks must use only that group's members.
- **`canSwitchSqlUser`** only allows the SQL super-user
  (`CUBEJS_SQL_SUPER_USER`) to switch to an address on `NETWORK_EMAIL_DOMAINS`
  in `src/cube/access.js` (`apps.teamschools.org`, `kippmiami.org`) — the
  Superset impersonation path, triggered by a `WHERE __user = '<email>'` filter.
  It is an exact-domain allowlist, not a suffix test, so it bounds the
  super-user to real staff addresses. Add a domain only when staff sign in with
  it (check `dim_staff_cube_access.google_email`); never widen it to a suffix or
  wildcard.

## Semi-additive / period-end snapshot measures

Period-end values (chronic absence, ADA tier, truancy rate) are materialized in
dbt at period grain, never computed at query time. Each value is a row in
`fct_student_attendance_enrollment_periods`, read via
`student_attendance_enrollment_periods_view` filtering its `period_type`
dimension (`year` / `month` / `week`). Cube filters to the right row and
computes nothing.

**The two student attendance views split on weighting, not on time grain.**
`student_attendance_enrollment_daily_view` measures are day-weighted — ratios of
summed day counts, additive over any date range.
`student_attendance_enrollment_periods_view` measures are student-weighted —
counts of students past a cumulative threshold at period end, non-additive
across periods because `n_membership_days_ytd` accumulates from the start of the
academic year. Routing consequence: ADA and every attendance-rate measure exist
only on `student_attendance_enrollment_daily_view`; chronic absence, tier mix
and truancy exist only on `student_attendance_enrollment_periods_view`; a
question wanting both is two queries. A day-weighted cumulative ADA on the
periods cube would equal the daily view's ADA at year grain and be wrong summed
across month or week rows, because each row's cumulative days repeat the prior
rows', which is why it is not there. A student-weighted one diverges from the
daily view's ADA, so it must not reuse the name.

**Point-in-time enrollment headcount is a pinned date on
`student_attendance_enrollment_daily_view`.** The fact carries a row for every
enrolled calendar day, break days included, and for the days after exit until
the student's next stint in the region, so any date resolves — no anchor flag,
and none available. `count_students` filters `is_enrolled`; a new student count
on this cube must too. Pin `attendance_date`, not `dates_date_day` (see the
partition-pruning rule above).

**Nested-aggregate and rank multi-stage measures are viable on both attendance
facts, the daily one included:** `grain: { include: [...] }` (a per-school ratio
summed or averaged across schools) and `type: rank` with
`grain: { exclude: [...] }`. Other multi-stage types (`time_shift`,
`grain: { keep_only: [...] }` percent-of-total) are untested here. The cost is
slot time, not latency: Cube's compiled multi-stage SQL burns many times the
slot time of the equivalent hand-written query. So precompute in dbt for cost
when a value is a fixed period-end figure read often, and reach for multi-stage
when the second aggregation level depends on the query's own slice. Use `grain`,
not the superseded `add_group_by`, `reduce_by` or `group_by`. Only the Tesseract
planner reads `grain`; the legacy planner (`CUBEJS_TESSERACT_SQL_PLANNER=false`)
ignores it and returns wrong numbers without an error.

A value pinned to a range's last date (students enrolled on that date, beside
membership days summed over the range) is a `rolling_window` measure with
`trailing: 1 day` and `offset: end`. It can sit in one query with range totals,
and a `type: number` measure can divide one by the other. Two traps:

- With a `granularity`, each bucket reads the bucket's own last date, and the
  last bucket does not clip to the query's range end: a month-grain query ending
  10/15 returns the 10/31 headcount for October. Query the as-of date without a
  granularity.
- There is no academic-year granularity (see the custom-granularity rule under
  _Authoring conventions_), so a query grouped by `dates_academic_year` pins
  every year to the range end and returns rows for the final year only. Per-year
  period-end values need one query per year, or a dbt row.

The catch with a second aggregation level is semantic: a mean-of-school-rates
measure beside the pooled `pct_chronically_absent` puts two different network
numbers on one view, so it needs a `description` naming which question each
answers.

## Jinja in cube YAML

Cube data models support Jinja macros and `{% set %}` variables for SQL snippet
reuse. Before factoring with Jinja, check whether a dbt-derived dim column (e.g.
`dates.is_current_academic_year` from `{{ var("current_academic_year") }}`) is a
better fit — keeps Cube and dbt in lockstep.

## Measure filters and joined-cube references

Measure `filters:` SQL substitutes dimension expressions at compile time,
including `{other_cube.member}` references to joined cubes. Transitive joins
auto-resolve; don't add redundant intermediate-hop joins. "Column not found" in
a filter usually means the dimension SQL references a bare column on the
filtering cube — route through `{joined_cube.col}` instead.

## Cube can't classify an aggregate by a data-driven range

A dimension can't reference a measure (only surface one via `sub_query`), and a
range join matches rows, not aggregates. Mapping an aggregated value to a band
via per-row threshold rows (e.g. percent_correct → performance band) can't be
expressed in Cube — materialize that classification upstream in dbt.

## School weeks vs ISO weeks

PowerSchool's per-school school week (`week_start_monday`) is NOT a clean
Monday-Sunday grid — weeks split at month/term boundaries, so many days diverge
from ISO Monday. The enrollment topline surface
`int_extracts__student_enrollments_weeks` groups by `week_start_monday`. Use
`dim_dates.school_week_start_date` (same values, routed cleanly via the join)
rather than a raw fact column — Cube can throw "not found" on a `DATE` fact
column cast to `TIMESTAMP` in a BigQuery view.

**`student_attendance_enrollment_periods.period_type = 'week'` is the
PowerSchool school week, so group its rows by `period_start_date` — never by a
native `granularity: "week"` (ISO) on a date dimension.** ISO bucketing compiles
and runs, it does not throw, and silently returns a meaningless breakdown. There
is no query-time guard; the caller has to group correctly.

**The same trap exists at year grain on `dates.date_day`**: a native
`granularity: "year"` buckets on the CALENDAR year and splits every academic
year across two buckets. Group by `dates_academic_year_label` for anything
school-year-shaped.

## `prefix: true` join member names

A dimension on the fact with the same name as a member a `prefix: true` join
surfaces (`dates_school_week_start_date`) creates ambiguity Cube can't resolve
at query time. Route via the join when `dim_dates` carries the same value —
avoids the compile error and the redundant fact column.
