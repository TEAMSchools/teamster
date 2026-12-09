# Reset Student PW Security Groups Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Staff get Reset Student PW through per-school `rspw-*` security groups
whose members Dagster syncs from the roster, and Dagster stops touching admin
roles.

**Architecture:** `rpt_google_directory__admin_import` becomes the desired
membership (`group_key`, `email`, `org_unit_path`). A pure library function
diffs it against each group's live Cloud Identity memberships and applies adds
and removes through the resource. A thin Dagster asset replaces
`role_assignments_create`. A PEP 723 script, run by Charlie, creates the groups
and role assignments from the same model.

**Tech Stack:** dbt (BigQuery), Dagster, `google-api-python-client` (Cloud
Identity v1, Admin SDK Directory v1), pytest.

**Spec:** `docs/superpowers/specs/2026-12-08-rspw-security-groups-design.md`

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/cbini/feat/claude-rspw-security-groups`.
  Use `git -C <worktree>` and absolute paths on every call. Run `uv run`, never
  bare `python`/`dbt`/`dagster`.
- Group address: `rspw-<slug>@apps.teamschools.org`. Slug: the last segment of
  the student org unit path, lowercased, each run of characters outside
  `[a-z0-9]` replaced by `-`, leading and trailing `-` trimmed.
- Never remove a member with role `OWNER` or `MANAGER`, or any address ending
  `.gserviceaccount.com`.
- Skip removals for a group whose desired member set is empty.
- If any group would lose more than 25% of its removable members in one run,
  raise before ANY write (no adds, no removes).
- The new schedule ships with no `default_status`, so it starts STOPPED. Do not
  set `RUNNING`.
- Retire dbt models by `enabled: false`, never delete.
- `tests/resources/test_resource_google_directory.py` mixes mocked tests with
  live-API tests that change the real directory. Select tests with positive `-k`
  fragments only. Never run the file whole.
- Unit-testable logic lives in `src/teamster/libraries/`. A test that imports
  `teamster.code_locations.kipptaf.google.directory.assets` fails in a fresh
  worktree (no dbt manifest).
- No PII in commits, fixtures, or PR text: use `a@b.com`-style fixtures.

## Review Focus

1. Roster email casing differs from Google's (`Jane.Doe@` vs `jane.doe@`).
   Expect no churn: compare lowercased. Test in Task 1.
2. The Dagster service account is in a group with only `MEMBER` (its Manager
   role was lost). Expect it is never removed. Test in Task 1.
3. A group in the model does not exist yet (rollout incomplete). Expect an error
   string for that group and the other groups still sync. Test in Task 2.
4. A group has more than 1 page of members. Expect all pages read. Test in
   Task 2.
5. 2 org units produce the same slug. Expect the setup script to refuse to run.
   Test in Task 5.

---

### Task 1: Membership diff

**Files:**

- Modify: `src/teamster/libraries/google/directory/resources.py` (module-level,
  next to `members_for_created_users`)
- Test: `tests/resources/test_google_directory_rspw.py` (new; mocked only)

**Interfaces:**

- Produces:
  - `class MemberRemovalLimitError(Exception)`
  - `plan_member_changes(desired: dict[str, set[str]], current: dict[str, list[dict]], max_remove_fraction: float = 0.25) -> tuple[list[dict], list[dict]]`
    - `desired`: group_key → member emails.
    - `current`: group_key → Cloud Identity membership dicts
      (`{"name": "groups/g/memberships/m", "preferredMemberKey": {"id": email}, "roles": [{"name": "MEMBER"}]}`).
    - Returns `(adds, removes)`. `adds`: `{"groupKey", "email"}`, the shape
      `batch_insert_members` takes. `removes`: `{"groupKey", "email", "name"}`.
    - Raises `MemberRemovalLimitError` naming every group over the limit.

- [ ] **Step 1: Write the failing tests**

```python
def m(email, *roles):
    return {"name": f"groups/g/memberships/{email}", "preferredMemberKey": {"id": email},
            "roles": [{"name": r} for r in (roles or ("MEMBER",))]}

def test_adds_missing_and_removes_extra():
    adds, removes = plan_member_changes(
        {"g@x": {"a@b.com", "c@b.com", "e@b.com", "f@b.com"}},
        {"g@x": [m("a@b.com"), m("c@b.com"), m("e@b.com"), m("old@b.com")]})
    assert adds == [{"groupKey": "g@x", "email": "f@b.com"}]
    assert [r["email"] for r in removes] == ["old@b.com"]

def test_email_case_does_not_churn():
    assert plan_member_changes({"g@x": {"Jane.Doe@b.com"}},
                               {"g@x": [m("jane.doe@b.com")]}) == ([], [])

def test_never_removes_manager_owner_or_service_account():
    current = {"g@x": [m("a@b.com"), m("mgr@b.com", "MEMBER", "MANAGER"),
                       m("own@b.com", "MEMBER", "OWNER"),
                       m("sa@p.iam.gserviceaccount.com")]}
    assert plan_member_changes({"g@x": {"a@b.com"}}, current) == ([], [])

def test_empty_desired_skips_removals():
    assert plan_member_changes({"g@x": set()}, {"g@x": [m("a@b.com")]}) == ([], [])

def test_over_limit_raises_and_names_group():
    current = {"g@x": [m(f"{i}@b.com") for i in range(4)]}
    with pytest.raises(MemberRemovalLimitError, match="g@x"):
        plan_member_changes({"g@x": {"0@b.com", "1@b.com"}}, current)  # 2/4 = 50%

def test_exactly_at_limit_is_allowed():
    current = {"g@x": [m(f"{i}@b.com") for i in range(4)]}
    _, removes = plan_member_changes({"g@x": {"0@b.com", "1@b.com", "2@b.com"}}, current)
    assert len(removes) == 1  # 1/4 = 25%
```

- [ ] **Step 2: Run them and confirm they fail**

Run:
`uv run pytest tests/resources/test_google_directory_rspw.py -q 2>&1 | tail -n 5`
Expected: collection error,
`ImportError: cannot import name 'plan_member_changes'`.

- [ ] **Step 3: Implement `MemberRemovalLimitError` and `plan_member_changes` in
      `resources.py`**

The limit's denominator is the group's removable members (not Manager, Owner or
service account). Sort `adds` and `removes` by `(groupKey, email)` so the output
is stable. Google-style docstring.

- [ ] **Step 4: Run the tests and confirm they pass**

Run:
`uv run pytest tests/resources/test_google_directory_rspw.py -q 2>&1 | tail -n 5`
Expected: `6 passed`.

- [ ] **Step 5: Commit**

```bash
git -C <worktree> add src/teamster/libraries/google/directory/resources.py tests/resources/test_google_directory_rspw.py
git -C <worktree> commit -m "feat(google): plan rspw group membership adds and removes"
```

### Task 2: Resource list, delete and sync

**Files:**

- Modify: `src/teamster/libraries/google/directory/resources.py`
- Test: `tests/resources/test_google_directory_rspw.py`

**Interfaces:**

- Consumes: `plan_member_changes`, `MemberRemovalLimitError` (Task 1); existing
  `batch_insert_members`, `_execute_batch_with_retry`, `_backoff`,
  `_retryable_execute`.
- Produces:
  - `GoogleDirectoryResource.list_group_memberships(self, group_key: str) -> list[dict]`:
    Cloud Identity `groups.lookup` then
    `groups.memberships.list(parent=..., pageSize=200)`, following
    `nextPageToken`. Each `.execute()` goes through
    `_backoff(_retryable_execute(...))`. Uses `response.get("memberships", [])`.
  - `GoogleDirectoryResource.batch_delete_members(self, members: list[dict]) -> list[str]`:
    `members` carry `"name"`. Batches of 40, each through
    `_execute_batch_with_retry(service=self._identity)` calling
    `groups().memberships().delete(name=...)`, sleeping 1s between batches like
    `batch_insert_members`. Returns error strings.
  - `sync_group_members(google_directory: GoogleDirectoryResource, desired: dict[str, set[str]]) -> tuple[list[dict], list[dict], list[str]]`
    (module function): lists each desired group. A group whose list raises
    `errors.HttpError` adds an error string and is left out of `current` and
    `desired`. Then `plan_member_changes`, then `batch_insert_members(adds)` and
    `batch_delete_members(removes)`. Returns `(adds, removes, errors)`.
    `MemberRemovalLimitError` propagates.

- [ ] **Step 1: Write the failing tests** (reuse `_make_batch_side_effect` by
      importing it from `tests/resources/test_resource_google_directory.py` is
      not possible: `tests/` has no `__init__.py`. Copy that 15-line helper into
      the new file.)

```python
def test_list_group_memberships_reads_every_page():
    # memberships.list execute side_effect: page 1 has nextPageToken "t", page 2 has none
    assert [x["name"] for x in resource.list_group_memberships("g@x")] == ["m1", "m2"]
    # second list call received pageToken="t"

def test_batch_delete_members_deletes_by_name():
    # delete called with name="groups/g1/memberships/m1"; returns []

def test_sync_skips_a_group_whose_lookup_fails_and_syncs_the_rest():
    # list_group_memberships raises HttpError(404) for "missing@x", returns [] for "g@x"
    adds, removes, errs = sync_group_members(resource, {"missing@x": {"a@b.com"}, "g@x": {"c@b.com"}})
    assert adds == [{"groupKey": "g@x", "email": "c@b.com"}]
    assert len(errs) == 1 and "missing@x" in errs[0]

def test_sync_writes_nothing_when_a_group_is_over_the_limit():
    # patch list_group_memberships, batch_insert_members, batch_delete_members with MagicMocks
    with pytest.raises(MemberRemovalLimitError):
        sync_group_members(resource, {...})
    batch_insert.assert_not_called(); batch_delete.assert_not_called()
```

Patch methods on the frozen resource with `object.__setattr__`
(`tests/CLAUDE.md`).

- [ ] **Step 2: Run them and confirm they fail**

Run:
`uv run pytest tests/resources/test_google_directory_rspw.py -q 2>&1 | tail -n 5`
Expected: 4 new failures (`AttributeError` or `ImportError`), 6 earlier passes.

- [ ] **Step 3: Implement the 3 members listed under Produces**

- [ ] **Step 4: Run the tests and confirm they pass**

Run:
`uv run pytest tests/resources/test_google_directory_rspw.py -q 2>&1 | tail -n 5`
Expected: `10 passed`.

- [ ] **Step 5: Commit**

```bash
git -C <worktree> add src/teamster/libraries/google/directory/resources.py tests/resources/test_google_directory_rspw.py
git -C <worktree> commit -m "feat(google): list, delete and sync rspw group members"
```

### Task 3: Desired membership model

**Files:**

- Modify:
  `src/dbt/kipptaf/models/extracts/google/directory/rpt_google_directory__admin_import.sql`
- Modify:
  `src/dbt/kipptaf/models/extracts/google/directory/properties/rpt_google_directory__admin_import.yml`
- Modify: `src/dbt/kipptaf/standard-baseline.tsv` (remove the 2
  `rpt_google_directory__admin_import` rows, #5811)

**Interfaces:**

- Produces: columns `group_key` (string), `email` (string), `org_unit_path`
  (string), 1 row per (`group_key`, `email`).

- [ ] **Step 1: Rewrite the model**

Keep the `staff_roster` CTE's joins and filter (roster ×
`stg_google_directory__users` × `int_people__location_crosswalk`, active,
`user_principal_name is not null`), and add
`x.location_google_student_org_unit_path is not null`. Drop the roles, orgunits
and role_assignments joins. Derive the slug in 2 CTE steps to respect S8 (last
segment, then lowercase and replace). `email` is `sr.google_email`. Put
`-- Workspace domain of the rspw-* security groups.` above the
`'@apps.teamschools.org'` literal (S20).

- [ ] **Step 2: Update the properties YAML**

Replace the 6 columns with the 3 above, each with `data_type: string` and a
1-line description. Add `dbt_utils.unique_combination_of_columns` on
`group_key`, `email`. Add `config.meta.contains_pii: true` on `email`. Read
`.claude/rules/ferpa-pii.md` first.

- [ ] **Step 3: Build it**

Invoke `dbt-local-dev` first. Then run
`uv run dbt deps --project-dir <worktree>/src/dbt/kipptaf` on its own, then
`uv run dbt build --select rpt_google_directory__admin_import --project-dir <worktree>/src/dbt/kipptaf 2>&1 | tail -n 15`.
Expected: model and test PASS.

- [ ] **Step 4: Check the output against the spec**

With the BigQuery MCP, against the dev relation: expect 24 distinct `group_key`,
one `org_unit_path` per `group_key`, and
`rspw-courage-academy@apps.teamschools.org` present. The row count per
`org_unit_path` should match the investigation (Courage Academy 42, NCA 116)
within a day's roster change.

- [ ] **Step 5: Run the layer check and lint**

Run the `dbt parse` and `scripts/check_dbt_standard.py` steps the way
`.github/workflows/dbt-standard.yaml` does. Then `trunk check --force --no-fix`
on the 3 files (cwd: worktree). Expected: no new findings, and no stale baseline
rows.

- [ ] **Step 6: Commit**

```bash
git -C <worktree> add <the 3 files>
git -C <worktree> commit -m "feat(dbt): output rspw group memberships from rpt_google_directory__admin_import"
```

### Task 4: Sync asset and schedule

**Files:**

- Modify: `src/teamster/code_locations/kipptaf/google/directory/assets.py`
- Modify: `src/teamster/code_locations/kipptaf/google/directory/schedules.py`

**Interfaces:**

- Consumes: `sync_group_members`, `MemberRemovalLimitError` (Task 2); model
  columns (Task 3).
- Produces: asset `google_directory_rspw_members_sync`, key
  `[*key_prefix, "rspw_members_sync"]`, deps on the
  `rpt_google_directory__admin_import` asset key, check `zero_api_errors`
  (WARN), kinds `{"python", "task"}`. Schedule `<key>_schedule` on an in-process
  asset job, `cron_schedule="20 3 * * *"`,
  `execution_timezone=str(LOCAL_TIMEZONE)`, no `default_status`.

- [ ] **Step 1: Replace `google_directory_role_assignments_create` with the sync
      asset**

Query
`select group_key, email from kipptaf_extracts.rpt_google_directory__admin_import`.
Build `desired` as `defaultdict[str, set[str]](set)`. Call `sync_group_members`.
Log each error. Output metadata: `adds` and `removes` counts. Let
`MemberRemovalLimitError` fail the run.

- [ ] **Step 2: Swap the schedule**

Replace `google_directory_role_assignments_create_schedule` with the new
schedule, following the existing pattern. Update the `schedules` list and
imports.

- [ ] **Step 3: Verify it loads**

Run: `uv run python -m py_compile <both files>`. Then run
`uv run dagster-dbt project prepare-and-package --file src/teamster/code_locations/kipptaf/__init__.py`
from the worktree, then
`uv run python -c "import teamster.code_locations.kipptaf.google.directory.schedules"`.
Expected: no error.

- [ ] **Step 4: Commit**

```bash
git -C <worktree> add <both files>
git -C <worktree> commit -m "feat(google): sync rspw group members instead of assigning roles"
```

### Task 5: Group setup script

**Files:**

- Create: `scripts/google_directory_rspw_groups.py` (PEP 723:
  `google-api-python-client`, `google-auth-oauthlib`, `google-cloud-bigquery`)
- Test: `tests/scripts/test_google_directory_rspw_groups.py`
- Modify: `scripts/CLAUDE.md` (catalog row)

**Interfaces:**

- Consumes: model columns (Task 3).
- Produces: `groups_from_rows(rows: list[dict]) -> list[tuple[str, str]]`,
  sorted `(group_key, org_unit_path)` pairs. It raises `ValueError` naming the
  group when 1 `group_key` maps to 2 or more org units.

- [ ] **Step 1: Write the failing tests**

Load the script per `scripts/CLAUDE.md` _Testing standalone PEP 723 scripts_.

```python
def test_groups_from_rows_dedupes():
    rows = [{"group_key": "rspw-a@x", "org_unit_path": "/S/A"}] * 2
    assert mod.groups_from_rows(rows) == [("rspw-a@x", "/S/A")]

def test_groups_from_rows_refuses_slug_collision():
    rows = [{"group_key": "rspw-a@x", "org_unit_path": "/S/R1/A"},
            {"group_key": "rspw-a@x", "org_unit_path": "/S/R2/A"}]
    with pytest.raises(ValueError, match="rspw-a@x"):
        mod.groups_from_rows(rows)
```

- [ ] **Step 2: Run them and confirm they fail**

Run:
`uv run pytest tests/scripts/test_google_directory_rspw_groups.py -q 2>&1 | tail -n 5`
Expected: FAIL (file not found).

- [ ] **Step 3: Write the script**

Port `/tmp/claude-1000/s/671553920377/scratchpad/rspw_groups.py`. If that file
is gone, the spec and the pilot facts in #6651 describe it. The port keeps:

- the Desktop OAuth sign-in with `run_local_server(port=0, open_browser=False)`
- dry run by default
- the Directory wait-and-retry after `groups.create`
- `roleAssignments.list` with `userKey` only

It replaces `--school` with a BigQuery read of
`select distinct group_key, org_unit_path from kipptaf_extracts.rpt_google_directory__admin_import`
through `groups_from_rows`, using `--customer-id`, `--client-file` and
`--service-account`. The Workspace domain comes from `group_key`.

- [ ] **Step 4: Run the tests and confirm they pass**

Run:
`uv run pytest tests/scripts/test_google_directory_rspw_groups.py -q 2>&1 | tail -n 5`
Expected: `2 passed`.

- [ ] **Step 5: Add the catalog row to `scripts/CLAUDE.md`, then commit**

```bash
git -C <worktree> add scripts/google_directory_rspw_groups.py tests/scripts/test_google_directory_rspw_groups.py scripts/CLAUDE.md
git -C <worktree> commit -m "feat(google): add rspw group setup script"
```

### Task 6: Retire role code

**Files:**

- Modify: `src/teamster/code_locations/kipptaf/google/directory/assets.py`
  (remove `roles`, `role_assignments` and their schema imports)
- Modify: `src/teamster/code_locations/kipptaf/google/directory/schema.py`
  (remove `ROLES_SCHEMA`, `ROLE_ASSIGNMENTS_SCHEMA`)
- Modify: `src/teamster/libraries/google/directory/schema.py` (remove `Role`,
  `RoleAssignment`, `RolePrivilege` if nothing else imports them)
- Modify: `src/teamster/libraries/google/directory/resources.py` (remove
  `list_roles`, `list_role_assignments`, `batch_insert_role_assignments`,
  `_batch_by_distinct_org_unit`)
- Modify: `src/teamster/libraries/google/directory/ops.py` (remove
  `google_directory_role_assignment_create_op`)
- Modify: `tests/resources/test_resource_google_directory.py` (remove the
  `batch_insert_role_assignments` and `_batch_by_distinct_org_unit` tests and
  import)
- Modify:
  `src/dbt/kipptaf/models/google/directory/staging/properties/stg_google_directory__roles.yml`,
  `stg_google_directory__role_assignments.yml` (`config: enabled: false`)
- Modify: `src/teamster/libraries/google/CLAUDE.md`

- [ ] **Step 1: Make the removals**

Before each removal, `rg` the symbol across
`src/ tests/ scripts/ docs/ --glob '!docs/superpowers/**'` and confirm that no
other caller exists. In the library CLAUDE.md:

- Drop the _Role assignment batches are serialized per org unit_ paragraph and
  the `roles`/`roleAssignments` `maxResults` mention.
- Drop `batch_insert_role_assignments` from the batch-methods list.
- Add 1 line on `batch_delete_members`.

- [ ] **Step 2: Verify**

Run: `uv run pytest tests/resources/test_google_directory_rspw.py -q` plus
`uv run pytest tests/resources/test_resource_google_directory.py -q -k "batch_insert_members or _make or returns_empty or retries" 2>&1 | tail -n 5`.
Expected: all pass, no `ImportError`.

Run:
`uv run dbt parse --project-dir <worktree>/src/dbt/kipptaf 2>&1 | tail -n 5`.
Expected: no error.

Run:
`uv run python -c "import teamster.code_locations.kipptaf.google.directory.schedules"`.
Expected: no error.

- [ ] **Step 3: Lint and commit**

Run `trunk check --force --no-fix` on the changed YAML and markdown, then:

```bash
git -C <worktree> add <the files above>
git -C <worktree> commit -m "refactor(google): retire role assignment code"
```

## After the plan (not tasks)

- PR body: say that `docs/reference/automations.md` needs regenerating in a
  bootstrapped terminal (`scripts/CLAUDE.md` _Prerequisites_). It cannot run in
  the Codespace.
- Rollout, from the spec: merge with the schedule stopped. Charlie renames
  `rspw-courage` to `rspw-courage-academy` and runs the script for the other 23
  schools. Then the schedule starts.
