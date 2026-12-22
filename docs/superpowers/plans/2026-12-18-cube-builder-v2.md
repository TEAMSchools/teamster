# cube-builder on cube-match (builder v2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move the cube-builder's tools and docs off the old validator
(`scripts/cube_validation`) onto a new package, `scripts/cube_builder`, and
cube-match, without touching cube-match.

**Architecture:** The inventory code in `scripts/cube_validation/builder.py`,
and the helpers it imports, is ported into `scripts/cube_builder/` with its
tests. It reads Cube through a thin subclass of cube-match's client. The build
check uses cube-match's existing `setup --sheet` and `check --sheet`. The
cube-builder skill and the build guide are rewritten around both.

**Tech Stack:** Python 3 standard library, defusedxml (already used by
cube-match), pytest; Markdown.

**Spec:** `docs/superpowers/specs/2026-12-18-cube-builder-v2-design.md`

## Global Constraints

- Nothing under `scripts/cube_match/`, `tests/scripts/cube_match/` or
  `.claude/skills/cube-match/` changes.
- Nothing in `scripts/cube_builder/` or `tests/scripts/cube_builder/` imports
  `scripts/cube_validation` or `cube_validation`.
- Run everything with `uv run` from the worktree
  `/workspaces/teamster/.claude/worktrees/cristinabaldor/feat/claude-cube-builder-v2`.
- Python standards: `src/teamster/CLAUDE.md` (Google docstrings, type hints,
  `X | None`). Comments: `.claude/rules/comments.md`.
- GitHub and committed text carries field and member names and counts only: no
  student or staff names or numbers.
- Every commit ends with `Refs #6955` and the repo's co-author line; stage files
  by name.

## Review Focus

1. A members listing where Cube refuses one measure: that measure is skipped
   with its reason and the listing goes on (ported test
   `test_members_skips_a_measure_that_fails_to_compile`).
2. `inventory` run before `members`, or with an unreadable members file: a
   one-line error naming the file and the command to run, exit code 2, never a
   traceback (new test in Task 4).
3. A catalog file with no section for the slug: `inventory` prints a header and
   no rows and says the slug was not found (new test in Task 3).
4. cube-match renames the private `Cube._call` the subclass uses: a test fails
   at once instead of `members` breaking live (new test in Task 1).
5. A workbook with odd or partial XML: `inventory-workbook` lists what it can
   and never crashes (ported test `test_inventory_survives_odd_xml`).

---

### Task 1: Package, Cube members and the same-SQL check

**Files:**

- Create: `scripts/cube_builder/__init__.py`,
  `scripts/cube_builder/__main__.py`, `scripts/cube_builder/members.py`
- Create: `tests/scripts/cube_builder/conftest.py`,
  `tests/scripts/cube_builder/test_members.py`

**Interfaces:**

- Produces:
  - `class BuilderCube(cube_match.cube.Cube)` with `meta(self) -> dict` (the
    `/meta` JSON, through the inherited `_call("GET", "/meta")`).
  - `@dataclass(frozen=True) class Member` with the old fields:
    `name, cube, kind, title, description, sql, sql_fingerprint, fact: str` and
    `view: bool = False`.
  - `members(cube: BuilderCube, skipped: list[dict] | None = None) -> list[Member]`
  - `same_sql(found: list[Member]) -> list[list[Member]]`
  - Module-private ports:
    `_measure_expression(sql: str, view: str, measure: str) -> str` (from
    `pipeline.measure_expression`), `_sql_fingerprint(sql: str) -> str` (from
    `decisions.sql_fingerprint`), `_FACT_TABLE` (from `cube_client.FACT_TABLE`).

- [ ] **Step 1: Write the test loader and the failing tests.**
      `tests/scripts/cube_builder/conftest.py` registers `scripts/cube_builder`
      as top-level `cube_builder`, and `scripts/cube_match` as `cube_match` if
      not yet registered, the same way `tests/scripts/cube_match/conftest.py`
      does. Port these tests from
      `tests/scripts/cube_validation/test_builder.py` into `test_members.py`,
      with a fake Cube that has `meta()` and
      `compile(query, raw_member=None) -> cube_match.cube.Compiled` in place of
      the old `compiled()`:
  - `test_members_compiles_every_measure_once`
  - `test_members_skips_a_measure_that_fails_to_compile` (the fake raises
    `cube_match.cube.CubeError`)
  - `test_members_lists_dimensions_without_compiling_them`
  - `test_members_gives_a_view_measure_the_kind_measure`
  - `test_measure_expression_keeps_a_from_inside_a_function`
  - every `test_same_sql_*` test (5)

  Add:

  ```python
  def test_builder_cube_reads_meta_through_cube_match():
      calls = []
      cube = members.BuilderCube(
          "https://cube.example/cubejs-api/v1", "s", "analyst@example.org",
          fetch=lambda m, u, h, b: calls.append((m, u)) or {"cubes": []},
          sleep=lambda s: None,
      )
      assert cube.meta() == {"cubes": []}
      assert calls == [("GET", "https://cube.example/cubejs-api/v1/meta")]
  ```

- [ ] **Step 2: Run and see them fail.**
      `uv run pytest tests/scripts/cube_builder -q`. Expected: collection or
      import errors (no `cube_builder.members`).

- [ ] **Step 3: Implement `members.py`.** Port `Member`, `members` and
      `same_sql` from `scripts/cube_validation/builder.py`. `members` calls
      `cube.compile({"measures": [name]})` (its SQL is already bound, so no
      `bind`), catches `cube_match.cube.CubeError`, and reads the fact from
      `_FACT_TABLE` on the compiled SQL. `__main__.py` calls
      `cli.main(sys.argv[1:])` (Task 4 creates `cli.py`; until then it may
      import nothing).

- [ ] **Step 4: Run and see them pass.**
      `uv run pytest tests/scripts/cube_builder -q`. Expected: all pass.

- [ ] **Step 5: Commit**
      `scripts/cube_builder/__init__.py scripts/cube_builder/__main__.py scripts/cube_builder/members.py tests/scripts/cube_builder/conftest.py tests/scripts/cube_builder/test_members.py`
      with
      `feat(cube-builder): package with Cube members and the same-SQL check`.

### Task 2: Workbook field inventory

**Files:**

- Create: `scripts/cube_builder/workbook_fields.py`
- Test: `tests/scripts/cube_builder/test_workbook_fields.py`, fixture
  `tests/scripts/cube_builder/fixtures/dki_grid.twb` (copied from
  `tests/scripts/cube_validation/fixtures/`)

**Interfaces:**

- Produces: `@dataclass(frozen=True) class FieldUse` (the old fields,
  `sheets: tuple[str, ...]`),
  `workbook_inventory(twb_xml: str) -> list[FieldUse]`.
- Ports, module-private, only what `workbook_inventory` reaches: from
  `find_field`: `FIELD_REF`, `AGG_PREFIXES`, `filter_field`, `is_value`,
  `calculated_fields`, `aggregated_fields`, `bins`, `group_fields`,
  `sheet_fields`, `parse_workbook` and what those call; from `tableau`:
  `bare_name`, `unquote`. Parse XML with defusedxml, as cube-match does.

- [ ] **Step 1: Port the failing tests:**
      `test_inventory_lists_each_field_once_with_all_its_sheets`,
      `test_inventory_expands_code_groups_in_formulas`,
      `test_inventory_marks_parameters_urls_and_identity_fields_presentation`,
      `test_inventory_survives_odd_xml`,
      `test_inventory_keeps_each_formula_of_calcs_sharing_a_caption`,
      `test_inventory_shows_the_formula_inside_an_aggregated_calc`,
      `test_inventory_shows_the_groups_of_a_code_group_on_a_shelf`,
      `test_inventory_lists_a_code_group_used_only_as_a_filter`,
      `test_inventory_lists_a_measure_shown_only_through_measure_values`,
      `test_inventory_skips_measures_a_measure_names_filter_excludes`,
      `test_inventory_lists_a_group_on_a_mark_card`,
      `test_inventory_lists_a_group_on_a_row_shelf_without_a_derivation`, each
      calling `workbook_fields.workbook_inventory`.
- [ ] **Step 2: Run and see them fail.** Expected: import error.
- [ ] **Step 3: Implement `workbook_fields.py`** by porting `_sheet_uses`,
      `workbook_inventory` and the helpers above.
- [ ] **Step 4: Run and see them pass.**
      `uv run pytest tests/scripts/cube_builder -q`.
- [ ] **Step 5: Commit** with `feat(cube-builder): workbook field inventory`.

### Task 3: Catalog rows and the 3-source inventory

**Files:**

- Create: `scripts/cube_builder/inventory.py`
- Test: `tests/scripts/cube_builder/test_inventory.py`

**Interfaces:**

- Consumes: `Member` (Task 1), `FieldUse` (Task 2).
- Produces: `@dataclass(frozen=True) class InventoryRow` (the old fields),
  `catalog_rows(markdown: str, slug: str) -> list[dict]`,
  `inventory(catalog: list[dict], review: list[FieldUse], asana: list[dict], found: list[Member]) -> list[InventoryRow]`.

- [ ] **Step 1: Port the failing tests:**
      `test_catalog_rows_reads_the_dashboards_measures_and_dimensions` and every
      remaining `test_inventory_*` that calls `builder.inventory` or
      `builder.catalog_rows` (the join, disagreements, deferred Asana items,
      where-names, view and cube prefixes, titles). Add:

  ```python
  def test_catalog_rows_for_a_slug_with_no_section_is_empty():
      assert inventory.catalog_rows("## other_dashboard\n| a | b |\n", "lit_dashboard") == []
  ```

- [ ] **Step 2: Run and see them fail.** Expected: import error.
- [ ] **Step 3: Implement `inventory.py`** by porting `catalog_rows`,
      `inventory` and their private helpers (`_plain`, `_catalog_names`,
      `_cell_matches`, `_caption_name`, `_same_field`, `_statuses`,
      `_find_member`).
- [ ] **Step 4: Run and see them pass.**
- [ ] **Step 5: Commit** with
      `feat(cube-builder): catalog rows and the 3-source inventory`.

### Task 4: Commands

**Files:**

- Create: `scripts/cube_builder/cli.py`
- Modify: `scripts/cube_builder/__main__.py`, `scripts/CLAUDE.md` (a catalog row
  for `cube_builder/`)
- Test: `tests/scripts/cube_builder/test_cli.py`

**Interfaces:**

- Consumes: Tasks 1 to 3.
- Produces: `main(argv: list[str]) -> int` with:
  - `members --out <path> [--cube-url URL]`: writes
    `{"members": [asdict(Member)...], "skipped": [...], "cube_host": <client host>}`
    and prints `same SQL: a, b` per group. Builds `BuilderCube` from
    `CUBE_REST_URL`/`--cube-url`, `CUBE_API_SECRET` and `CUBE_MATCH_EMAIL`, like
    `cube_match.cli.make_cube`.
  - `inventory-workbook <twb>`: prints the `FieldUse` list as JSON.
  - `inventory <catalog> <slug> --review <review.json> --asana <asana.json> --members <members.json>`:
    prints the markdown table
    (`| field | kind | member | sources | disagreement |`), a blank line, then
    JSON.
  - Bad input (a missing file, unreadable JSON, a non-list JSON, broken XML)
    prints one line to stderr and returns 2.

- [ ] **Step 1: Port the failing tests:**
      `test_members_command_writes_json_and_prints_groups` (no `cube_source`),
      `test_inventory_workbook_command_prints_json`,
      `test_inventory_workbook_command_refuses_a_missing_or_broken_file`,
      `test_inventory_command_prints_a_table_then_json`, all through `cli.main`.
      Add:

  ```python
  def test_inventory_without_a_members_file_says_to_run_members(tmp_path, capsys):
      catalog = tmp_path / "c.md"; catalog.write_text("## lit_dashboard\n")
      (tmp_path / "r.json").write_text("[]"); (tmp_path / "a.json").write_text("[]")
      code = cli.main(["inventory", str(catalog), "lit_dashboard",
                       "--review", str(tmp_path / "r.json"), "--asana", str(tmp_path / "a.json"),
                       "--members", str(tmp_path / "missing.json")])
      assert code == 2
      assert "run `members`" in capsys.readouterr().err
  ```

- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement `cli.py`**, wire `__main__.py`, and add the
      `scripts/CLAUDE.md` row: the package, its 3 commands, that `members` runs
      through the cube-match skill's runner and the other 2 need no credentials,
      and that its tests load it as top-level `cube_builder`.
- [ ] **Step 4: Run and see them pass**, plus the guard:
      `uv run pytest tests/scripts/cube_builder tests/scripts/cube_match -q` all
      pass, and
      `rg -n "cube_validation" scripts/cube_builder tests/scripts/cube_builder`
      prints nothing.
- [ ] **Step 5: Commit** with
      `feat(cube-builder): members, inventory-workbook and inventory commands`.

### Task 5: The cube-builder skill

**Files:**

- Modify: `.claude/skills/cube-builder/SKILL.md`

- [ ] **Step 1: Rewrite the intro, "Who owns what", Inventory, Sheet map, No
      duplicates, Build and Close-out** to the spec's _The build check_ and _The
      skill and guide_:
  - Commands: `uv run python -m scripts.cube_builder <command>`; `members` runs
    through the cube-match skill's runner; working files under
    `~/.cache/cube-builder/<slug>/`, never in git. The `.twb` download uses the
    cube-match skill's runner.
  - Owners: `cube-builder` owns kickoff through each piece's build check;
    `cube-match` owns whole-dashboard validation, rules and owner questions.
  - Sheet map: the "Validation file" column becomes "Entry" (the entry's name,
    or `skip: <reason>`); every sheet ends as an entry or a skip in the
    dashboard's cube-match file.
  - Build steps: the entry goes on the dashboard's cube-match branch;
    `setup --sheet <name>`; start a local Cube over the PR's model (`cube-ops`),
    `check --sheet <name> --cube-url <local>`; after merge and the production
    build, `check --sheet <name>` against production. A partial run never
    validates. Drop `--fact-dataset`, `--keep-also-fact`, `rebuild-sheet`,
    `read-sheet`, `compare`, `validate`, `sort`, `explain` and the
    validation-branch rules.
  - Owner questions: an `owner_question` rule and an Asana approval subtask, per
    the cube-match skill.
- [ ] **Step 2: Verify:**
      `rg -n "cube_validation|src/cube/validation|cube-validation" .claude/skills/cube-builder`
      prints nothing;
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix .claude/skills/cube-builder/SKILL.md </dev/null`
      has no findings beyond formatting.
- [ ] **Step 3: Commit** with
      `docs(cube-builder): the skill runs on cube-builder and cube-match`.

### Task 6: The build guide

**Files:**

- Modify: `docs/guides/cube-dashboard-build.md`

- [ ] **Step 1: Rewrite each section** to match Task 5's skill: the steps table,
      "2 checks: build check and validation", the inventory, sheet map, build
      and validation sections, owner questions, and the links. Links to
      `cube-validation.md` point to `cube-match.md`; the skill links point to
      `.claude/skills/cube-match/SKILL.md` and
      `.claude/skills/cube-builder/SKILL.md`. Keep "Results and the Asana sync"
      as it is.
- [ ] **Step 2: Verify:**
      `rg -n "cube_validation|src/cube/validation|cube-validation" docs/guides/cube-dashboard-build.md`
      prints nothing; trunk check as in Task 5.
- [ ] **Step 3: Commit** with
      `docs(cube-builder): build guide runs on cube-builder and cube-match`.

### Task 7: Done-when checks

- [ ] **Step 1:**
      `rg -n "cube_validation|src/cube/validation|cube-validation" .claude/skills/cube-builder docs/guides/cube-dashboard-build.md scripts/cube_builder tests/scripts/cube_builder`
      prints nothing.
- [ ] **Step 2:**
      `git diff origin/main --stat -- scripts/cube_match tests/scripts/cube_match .claude/skills/cube-match`
      prints nothing.
- [ ] **Step 3:**
      `uv run pytest tests/scripts/cube_builder tests/scripts/cube_match -q`
      passes; every test name listed in Tasks 1 to 4 exists in
      `tests/scripts/cube_builder`.
- [ ] **Step 4:** Push the branch and open the PR (`Closes #6955`, `Refs #6859`)
      from `.github/pull_request_template.md`.
