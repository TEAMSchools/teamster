# cube-builder on cube-match (builder v2): design

Issue: #6955. Refs #6859.

## Why

cube-match (#6952) replaced the old validator, `scripts/cube_validation`. The
old validator can't be deleted while the cube-builder skill still runs on it.
This change moves the builder off it, so a later pull request can delete the old
validator, its 2 skills and its guide in one step.

## Goals

- The cube-builder skill and `docs/guides/cube-dashboard-build.md` name only
  cube-match and the new builder package: no `scripts/cube_validation`, no
  `src/cube/validation`, no `cube-validation` or `cube-validation-answers`
  skill.
- The builder's inventory commands keep working, with their tests.
- Each build PR is checked before it merges, against a local Cube, and again in
  production after it merges.

## Non-goals

- Deleting the old validator. That is the next pull request.
- New builder features. The inventory works as it does today.
- Validation itself. Whole-sheet validation, rules and owner questions are
  cube-match's, unchanged.

## Anti-goals

- Changing cube-match. Nothing under `scripts/cube_match/`,
  `tests/scripts/cube_match/` or `.claude/skills/cube-match/` changes, and its
  tests must pass untouched. The analyst asked for this explicitly: the
  validator is in a good place and must not be disturbed.

## Approaches considered

1. **A separate package, `scripts/cube_builder/` (chosen).** The inventory code
   moves there from the old validator, with its tests. It uses cube-match's Cube
   client read-only, by import. The build check uses cube-match's existing
   commands. cube-match is not touched.
2. Add the inventory commands to cube-match's own command list. Rejected: it
   changes the validator's CLI and package for builder-only work.
3. Fold the inventory into cube-match's existing `workbook` and `members`
   commands. Rejected for the same reason, and it reshapes tested code.

How a build PR is checked was also settled: before merge and after (option A),
not after merge only.

## Decided

### The package

- `scripts/cube_builder/`, run as `uv run python -m scripts.cube_builder`, with
  commands:
  - `members`: lists Cube's members and reports members whose SQL is the same
    under 2 names (the old `same_sql` check). Needs credentials, so it runs
    through the cube-match skill's runner.
  - `inventory-workbook <twb>`: every field a workbook uses, with its role,
    formula and sheets. Offline.
  - `inventory <catalog file> <slug> --review review.json --asana asana.json`:
    one row per field across the gap catalog, the workbook review and Asana,
    with disagreements. Offline.
- The code comes from `scripts/cube_validation/builder.py` and the parts of its
  imports it needs (workbook field names, catalog parsing). Nothing imports
  `scripts/cube_validation`; helpers it needs are copied in or replaced by
  cube-match's public functions (`cube_match.cube.Cube`, `alias`, `bind`).
- Tests move to `tests/scripts/cube_builder/`, loaded like cube-match's tests.

### The build check

For a piece one sheet needs:

1. Add or update that sheet's entry in the dashboard's cube-match file, on the
   dashboard's cube-match branch (not a separate validation branch).
2. `setup --sheet <name>`: the entry's SQL reproduces Tableau's export.
3. Start a local Cube over the PR's model (the `cube-ops` skill), then
   `check --sheet <name> --cube-url <local Cube>`. For a dbt PR, the local
   model's `sql_table` points at the dev dataset, so both sides still run in one
   query.
4. After the PR merges and production has built it: `check --sheet <name>`
   against production. A partial run never validates and writes no result file;
   the dashboard is validated only by a full `check`.

### The skill and guide

- The cube-builder skill's Inventory, Sheet map, Build and Close-out steps use
  the new package and cube-match's commands. The sheet map's "Validation file"
  column becomes "Entry", holding the entry's name or `skip: <reason>`.
- Owner questions point to cube-match's way: an `owner_question` rule and an
  Asana approval subtask, not `ask-owner` and `record-answers`.
- `docs/guides/cube-dashboard-build.md` is rewritten to match, section by
  section; its links to `cube-validation.md` point to `cube-match.md`.
- `scripts/CLAUDE.md` gets a catalog row for `cube_builder/`.

## Left to the builder

- Whether the same-SQL check compares `/meta`'s member SQL text or each
  measure's compiled SQL. The old check compiled each measure; `/meta` text is
  cheaper. Pick the one that still catches the duplicates the old tests pin.
- Exact module split inside `scripts/cube_builder/`.
- Wording of the rewritten skill and guide, within the steps above.

## Done when

- `rg -n "cube_validation|src/cube/validation|cube-validation" .claude/skills/cube-builder docs/guides/cube-dashboard-build.md scripts/cube_builder tests/scripts/cube_builder`
  returns nothing.
- `git diff origin/main --stat -- scripts/cube_match tests/scripts/cube_match .claude/skills/cube-match`
  is empty, and `uv run pytest tests/scripts/cube_match -q` passes.
- `uv run pytest tests/scripts/cube_builder -q` passes, covering every behavior
  the old builder tests covered.
