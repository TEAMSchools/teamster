# Grow access exceptions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Grant Grow `School Assistant Admin` to anyone whose effective Cube
`staff_observations_scope` is `teaching_staff`, so data-team exceptions survive
the nightly Grow sync.

**Architecture:** `rpt_schoolmint_grow__users` left joins
`dim_staff_cube_access` on `google_email` and ORs
`staff_observations_scope = 'teaching_staff'` into the existing
`is_school_assistant_admin` predicate. Everything downstream (role ids,
`group_type`, the school PUT in `grow_user_sync`) already keys off that boolean,
so no Python changes.

**Tech Stack:** dbt (BigQuery), dbt unit tests, `uv run`.

**Spec:** `docs/superpowers/specs/2026-11-30-grow-access-exceptions-design.md`

Worktree:
`/workspaces/teamster/.claude/worktrees/cristinabaldor/feat/claude-grow-access-exceptions`
(branch `cristinabaldor/feat/claude-grow-access-exceptions`, issue #6515). Every
command below runs with `--project-dir <worktree>/src/dbt/kipptaf` or
`git -C <worktree>`; never the main checkout path.

## Global Constraints

- Only `teaching_staff` grants the role. `all_in_scope`, `reporting_chain`,
  `reporting_chain_or_below_rank`, `none`, and a missing mart row change
  nothing.
- A scope only adds School Assistant Admin; it never removes an ADP-derived
  role.
- No edit to `src/teamster/code_locations/kipptaf/level_data/grow/assets.py`.
- Documentation wording: a person gets School Assistant Admin when their Cube
  observations scope includes all teaching staff (`teaching_staff`).
- No PII in commits or the PR: fixtures use `example.org` addresses and made-up
  employee numbers.

## Review Focus

- Email case drift: the join is a plain `google_email` equality. Both sides are
  lower-case in prod today (0 mixed-case rows on 2026-11-30); a mixed-case value
  later would silently drop a grant. Pinned by fixture 601 using the same
  lower-case address on both sides; no lower() in `on` (S10).
- A duplicate `google_email` in the mart would fan out the roster. The existing
  `unique` test on `user_internal_id` (extracts folder, `severity: error`)
  catches it; no new test.
- An AP by tier who also has `teaching_staff` must not get the role twice:
  fixture 604.
- A roster member with no mart row (contractor-only or missing email) keeps
  their ADP roles: fixture 605.
- Prod regression: the change must alter no current Grow role except the 1
  person with a live `teaching_staff` exception row (Zendesk ticket 492836).
  Task 2 proves it with a dev build diffed against prod.

---

### Task 1: Grant School Assistant Admin from `teaching_staff` scope

**Files:**

- Modify:
  `src/dbt/kipptaf/models/extracts/schoolmint/rpt_schoolmint_grow__users.sql`
  (`staff` CTE, lines 27-94; `people` CTE, lines 133-134)
- Modify:
  `src/dbt/kipptaf/models/extracts/schoolmint/properties/rpt_schoolmint_grow__users.yml`
  (model description; 8 existing unit tests; 1 new unit test)
- Modify:
  `src/dbt/kipptaf/models/marts/dimensions/properties/dim_staff_cube_access.yml`
  (`staff_observations_scope` description, line ~222)
- Modify:
  `src/dbt/kipptaf/models/google/sheets/staging/properties/stg_google_sheets__people__cube_access_individual_exceptions.yml`
  (`staff_observations_scope` description, lines 271-276)

**Interfaces:**

- Consumes: `dim_staff_cube_access.google_email` (string),
  `dim_staff_cube_access.staff_observations_scope` (string enum).
- Produces: new `staff` CTE column `has_teaching_staff_observations_scope`
  (bool, never null). No contract column changes on the extract.

- [ ] **Step 1: Add the new input to every existing unit test**

Each of the 8 tests (`unit_grow_users_emits_no_role_users`,
`unit_grow_users_norole_no_account_not_emitted`,
`unit_grow_users_teacher_predicate_and_coach_precedence`,
`unit_grow_users_role_matrix`, `unit_grow_users_group_type_additive`,
`unit_grow_users_region_scope`, `unit_grow_users_ntnc_regional_observer`,
`unit_grow_users_miami_slr_region_scope`) gets this `given` entry, empty:

```yaml
- input: ref('dim_staff_cube_access')
  format: sql
  rows: |
    select
        cast(null as string) as google_email,
        cast(null as string) as staff_observations_scope
    from unnest([1])
    where false
```

- [ ] **Step 2: Write the failing unit test
      `unit_grow_users_teaching_staff_scope_grants_assistant_admin`**

Copy the `given` block of `unit_grow_users_emits_no_role_users` (same roster
column list, roles fixture with `r-saa`, school `sch-team`, empty memberships
and tags), then set:

- Roster: 5 active staff at `KIPP TEAM Academy`, `home_department_name`
  `Operations`, no manager, emails `u60N@example.org`:
  - 601, 602, 603, 605: `job_function` `DSOs`, `job_title` `Director`.
  - 604: `job_function` `Assistant School Leaders`, `job_title`
    `Assistant Principal`.
- `stg_schoolmint_grow__users`: an account for each of 601-605 (`usr-60N`,
  `roles` null), so no-role rows are emitted.
- `dim_staff_cube_access`: 601 `teaching_staff`, 602 `all_in_scope`, 603
  `reporting_chain`, 604 `teaching_staff`; no row for 605.

Expect (every row lists the same 3 columns):

```yaml
expect:
  rows:
    - {
        user_internal_id: 601,
        role_names: [School Assistant Admin],
        group_type: observers,
      }
    - { user_internal_id: 602, role_names: [], group_type: "" }
    - { user_internal_id: 603, role_names: [], group_type: "" }
    - {
        user_internal_id: 604,
        role_names: [School Assistant Admin],
        group_type: observers,
      }
    - { user_internal_id: 605, role_names: [], group_type: "" }
```

Description: pins that only `teaching_staff` grants School Assistant Admin, that
an AP by tier is not double-granted, and that a missing mart row changes
nothing.

- [ ] **Step 3: Run the unit tests and confirm only the new one fails**

Run: `uv run dbt deps --project-dir <worktree>/src/dbt/kipptaf` (fresh
worktree), then
`uv run dbt test --select "rpt_schoolmint_grow__users,test_type:unit" --project-dir <worktree>/src/dbt/kipptaf --target dev 2>&1 | tail -n 30`

Expected: FAIL. Either dbt rejects `dim_staff_cube_access` as an input the model
does not ref yet, or the new test fails on 601 (`role_names` `[]`). Both mean
the model does not read the mart yet.

- [ ] **Step 4: Implement the join and predicate**

In the `staff` CTE:
`left join {{ ref("dim_staff_cube_access") }} as sca on sr.google_email = sca.google_email`,
and add
`coalesce(sca.staff_observations_scope = 'teaching_staff', false) as has_teaching_staff_observations_scope`
in the simple-functions position (S6). In `people`, the assistant-admin column
becomes:

```sql
sr.tier in ('Assistant School Leaders', 'Deans')
or sr.has_teaching_staff_observations_scope as is_school_assistant_admin,
```

No SQL comment (S18); the rationale goes in YAML in Step 6.

- [ ] **Step 5: Run the unit tests and confirm all 9 pass**

Same command as Step 3. Expected: 9 PASS.

- [ ] **Step 6: Update the 3 descriptions**

- `rpt_schoolmint_grow__users` model description: add one sentence after the
  Regional Observer sentences: `School Assistant Admin` is also granted when the
  person's Cube observations scope includes all teaching staff
  (`dim_staff_cube_access.staff_observations_scope = teaching_staff`), which is
  how the data team grants AP-level Grow access through the Cube access
  individual exceptions sheet; other scope values leave Grow roles as ADP sets
  them.
- `dim_staff_cube_access.staff_observations_scope`: replace "Staff observation
  field visibility (same vocabulary)." with a description that keeps that
  meaning and adds: also read by `rpt_schoolmint_grow__users`, where
  `teaching_staff` (all teaching staff) grants Grow School Assistant Admin at
  the person's home school.
- `stg_google_sheets__people__cube_access_individual_exceptions.staff_observations_scope`:
  replace "No view consumes this yet, so it grants nothing today." with: no Cube
  view consumes it yet; `teaching_staff` (all teaching staff) grants Grow School
  Assistant Admin at the person's home school through the Grow user sync. Keep
  the vocabulary sentence.

- [ ] **Step 7: Lint and layer-check**

Run (cwd = worktree):
`/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <the 4 modified files> </dev/null 2>&1 | tail -n 20`
Expected: no lint findings (formatting-only is fine; the hook fixes it).

Run: `git -C <worktree> diff -U0 > <scratchpad>/grow-diff.txt`, then
`uv run scripts/check_dbt_standard.py --project-dir src/dbt/kipptaf --diff <scratchpad>/grow-diff.txt 2>&1 | tail -n 20`
Expected: no new violations (an `rpt_` reading a mart is an allowed edge).

- [ ] **Step 8: Commit**

```bash
git -C <worktree> add -u
git -C <worktree> commit -m "feat(extracts): grant Grow School Assistant Admin from teaching_staff observations scope

Refs #6515

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 2: Prove no current Grow role changes

**Files:** none modified.

**Interfaces:**

- Consumes: Task 1's model.
- Produces: a row count for the PR body.

- [ ] **Step 1: Build the extract into dev, deferring to prod**

Run:
`uv run dbt build --select rpt_schoolmint_grow__users --project-dir <worktree>/src/dbt/kipptaf --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod 2>&1 | tail -n 20`
(read the `dbt-local-dev` skill first if the state path or defer behaves
unexpectedly). Expected: model and its data tests PASS.

- [ ] **Step 2: Diff dev against prod**

Query via the BigQuery MCP: full outer comparison on `user_internal_id` between
`zz_cristinabaldor_kipptaf_extracts.rpt_schoolmint_grow__users` and
`kipptaf_extracts.rpt_schoolmint_grow__users`, counting rows where
`array_to_string(role_ids, ',')` or `group_type` differ, plus rows present on
only one side. First confirm the prod
`stg_google_sheets__people__cube_access_individual_exceptions` table holds the
ticket 492836 row (rebuilt after the sheet edit). Expected: exactly 1 changed
row, the ticket's requester, whose `role_names` gain `School Assistant Admin`
and whose `group_type` stays `observers`; 0 one-sided rows. Any other changed
row must be a person with `teaching_staff` in `dim_staff_cube_access` who is not
School Admin or School Assistant Admin by tier. Report the count, never the
rows, in the PR.

- [ ] **Step 3: Push and open the PR**

Push the branch, open the PR from `.github/pull_request_template.md` with
`Closes #6515`, and include the Task 2 count. Then follow the root CLAUDE.md
offer (watch CI, respond to `claude-review`).
