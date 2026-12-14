# Cube validation: `validate` command and thinner skill Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** One `validate <file> --local-main` command that re-keys formula
fingerprints, compares, applies decisions, sorts and reports whether Cube Cloud
serves the validated model; and `cube-validation/SKILL.md` cut to a runbook with
no rule lost.

**Architecture:** New module `scripts/cube_validation/validate.py` holds the
rules (re-key, sort skip, deployed check) as pure-ish functions. `cli.py` gets a
`validate` subcommand that runs the steps in 1 Cube session by calling the
compare and sort bodies, which move out of `_dispatch` into functions that take
an open session. `sort.py` records a digest of a full sort's inputs. The docs
move follows the rule ledger.

**Tech Stack:** Python 3 (`uv run`), pytest with the fakes in
`tests/scripts/cube_validation/test_cli.py`, MkDocs, trunk.

**Spec:**
`docs/superpowers/specs/2026-12-10-cube-validation-validate-command-design.md`
and its ledger
`docs/superpowers/specs/2026-12-10-cube-validation-validate-command-rule-ledger.md`.

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/cristinabaldor/feat/claude-cube-validation-validate-command`.
  Every command runs there; `git -C <worktree>`; `uv run`, never bare `python`.
- Suite: `uv run --with duckdb pytest tests/scripts/cube_validation -q`.
- One test per rule, against the function that holds it. No cli-level copy of a
  rule's test. The conductor's ordering rules live only in `cli._validate`, so
  their tests go through `cli.main(["validate", ...])` with the `fakes` fixture,
  and that is their only copy.
- Do not edit `scripts/cube_validation/verdicts.py`, the
  `cube-validation-answers` skill, `src/cube/validation/ddi_suite.yml` or
  anything under `src/cube/validation/{explanations,reviews,verdicts}/`.
- No live BigQuery, Cube Cloud or Tableau call. Tests use fakes only.
- Comments and docstrings follow `.claude/rules/comments.md`. Skill and guide
  edits follow `.claude/rules/claude-md-editing.md`. Open `.claude/` files and
  `CLAUDE.md` files with the Read tool.
- Stage files by name (`git add <paths>`), never `-A`/`-u`/`.`. Commit messages
  end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and carry
  `Refs #6716`.
- The #6704 checks stay: `verdicts.not_production`, `sorted_elsewhere`,
  `formula_checked_elsewhere`, and the `same_tree` refusal in `cli`.

## Review Focus

- A `validate` run where nothing is stale and nothing changed: expect no
  BigQuery comparison query, no sort, and exit 0. (Task 4 test
  `test_validate_skips_the_sort_when_nothing_changed`.)
- A re-key on a file whose formula decision sits beside comments and other
  decisions: expect only that decision's `measure` line to change in meaning,
  every other decision and the file's top-level keys untouched. (Task 3 test
  `test_apply_rekeys_changes_only_the_measure`.)
- `validate` without `--local-main` and with `CUBE_REST_URL` unset: expect the
  same refusal `compare` gives today, before anything runs. (Task 4 test
  `test_validate_without_a_cube_refuses_before_comparing`.)
- Cube Cloud unreachable during the deployed check: expect exit 0, verdicts
  written, and a "Cube Cloud not checked" line. (Task 5 test
  `test_deployed_check_never_fails_the_command`.)
- A comparison whose Cube SQL changed since its result: expect no re-key, a
  compare of it, and its formula decision reading re-confirm. (Task 3 test
  `test_find_rekeys_skips_a_comparison_that_is_not_current`.)

## Deviations from the spec, decided here

- The sequencing lives in `cli._validate`, not `validate.py`: it needs the
  session, warehouse and Tableau factories the test fakes replace in `cli`, and
  `validate.py` importing `cli` would be a cycle. The rule functions live in
  `validate.py` as the spec says.
- The re-key's staleness check expands SQL as of now, which reads view history
  from BigQuery (cached locally) and the school list, as `compare`'s staleness
  check does today. "No BigQuery query" in the spec's sort-skip section means no
  billed comparison query; the PR body says so.
- The sort is skipped only when `compare` returned None (it composed nothing) as
  well as when the digest matches: a `compare` that composed a run marks
  verdicts stale, and only a sort clears that.
- The second re-key pass runs only when `compare` returned a run.

---

### Task 1: Move the compare and sort bodies out of `_dispatch`

**Files:**

- Modify: `scripts/cube_validation/cli.py` (the `compare` and `sort` branches of
  `_dispatch`)
- Test: existing `tests/scripts/cube_validation/test_cli.py` (no new test)

**Interfaces:**

- Produces:
  - `_compare_in(args: argparse.Namespace, cfg: ViewConfig, own: ViewConfig, session: tuple[Cube, str, dict | None], known: dict[Path, str]) -> RunResult | None`:
    runs `compare.compare` inside `tableau_session()` and `_warehouse(args)`,
    then the verdict branch exactly as today (`from_production` /
    `not_production` / `mark_compared`). Returns the run.
  - `_sort_in(args: argparse.Namespace, cfg: ViewConfig, own: ViewConfig, session: tuple[Cube, str, dict | None], *, trace: bool, comparisons: list[str] | None, manifest: Path, trace_max_minutes: float, explanations: bool) -> None`:
    `sort.sort_run(...)` then `verdicts.write(...)` exactly as today.
  - `_sort_check(cfg: ViewConfig, own: ViewConfig) -> Callable[[str | None], None]`:
    the `same_tree` refusal, built before the session as today.

- [ ] **Step 1: Refactor.** The `compare` branch becomes
      `with _cube_session(args, known) as session: run = _compare_in(...)`, the
      `sort` branch
      `with _cube_session(args, known, _sort_check(cfg, own)) as session: _sort_in(...)`.
      No behavior change; docstrings move with the code.
- [ ] **Step 2: Run the suite.** Expected: same pass count as before the change
      (record it first with `-q | tail -n 3`).
- [ ] **Step 3: Commit**
      `refactor(cube-validation): run compare and sort inside a given Cube session`.

### Task 2: A full sort records a digest of its inputs

**Files:**

- Modify: `scripts/cube_validation/sort.py` (`sort_run`, new `inputs_digest`)
- Test: `tests/scripts/cube_validation/test_sort.py`

**Interfaces:**

- Produces:
  - `INPUTS_KEY = "inputs"` in `sort.py`.
  - `inputs_digest(run: RunResult, explanations: Path | None, sorted_on: dict | None) -> str`:
    sha256 hex of JSON over `run.moments` (as JSON), `run.entries`,
    `run.fingerprints`, `run.missing`, `run.skipped`, every
    `explanations/*__*.sql` file as `[name, text]` sorted by name (empty list
    when the folder is None or absent), `sorted_on`, `formula.CHECK_VERSION` and
    `POSTED_VERSION`. It leaves out `run.measure_fingerprints` and the decisions
    on purpose: a re-key or a decision changes no input of the sort.
  - `sort_run` writes `INPUTS_KEY` into `sort.json` only when `complete`
    (explanations ran and no `--comparison`); a trace does not matter.

- [ ] **Step 1: Write the failing tests** in `test_sort.py`:
  - `test_inputs_digest_changes_with_an_explanation_file` (write a
    `c1__cube_only.sql` file, digest, edit it, digest again: differ).
  - `test_inputs_digest_ignores_measure_fingerprints` (2 runs differing only in
    `measure_fingerprints`: equal).
  - `test_inputs_digest_changes_with_the_cube` (`sorted_on` tree `a` vs `b`).
  - `test_a_narrowed_sort_writes_no_inputs_key` and
    `test_a_full_sort_writes_the_inputs_key`: `sort_run` is exercised end to end
    only through `cli.main(["sort", ...])` with the `fakes` fixture in
    `test_cli.py`; put these 2 there, beside the other sort tests (they are the
    rule's only copy).
- [ ] **Step 2: Run**
      `uv run --with duckdb pytest tests/scripts/cube_validation/test_sort.py -q -k inputs`.
      Expected: FAIL (`inputs_digest` not defined).
- [ ] **Step 3: Implement** `inputs_digest` and the write in `sort_run`; add the
      key's comment beside the other `sort.json` keys.
- [ ] **Step 4: Run** the suite. Expected: all pass.
- [ ] **Step 5: Commit**
      `feat(cube-validation): record a full sort's inputs digest`.

### Task 3: The re-key

**Files:**

- Create: `scripts/cube_validation/validate.py`
- Modify: `scripts/cube_validation/latest.py` (new `set_measure`),
  `scripts/cube_validation/results.py` (new `set_run_measures`,
  `saved_decisions_fingerprint`)
- Test: `tests/scripts/cube_validation/test_validate.py`,
  `tests/scripts/cube_validation/test_pipeline_slices.py` (1 pin test)

**Interfaces:**

- Produces, in `validate.py`:
  - `@dataclass(frozen=True) class Rekey: comparison: str; old: str; new: str; decisions: tuple[str, ...]`
  - `find_rekeys(cfg: ViewConfig, results: dict[str, latest.Latest], today: dict[str, str], stale: dict[str, str]) -> list[Rekey]`:
    pure. For each confirmed comparison with a result, not in `stale`, whose
    `today[id]` is non-empty and differs from
    `result.data.get("measures", {}).get(id, "")`. `decisions` are the ids of
    formula decisions on that comparison with a `kinds` fingerprint whose
    `measure` equals the saved value; none when the saved value is empty.
  - `today_measures(cfg: ViewConfig, comparisons: list[Comparison], *, cube: Cube, wh: Warehouse, schools: set[str]) -> dict[str, str]`:
    `pipeline.measure_fingerprint(cfg, c, Expand(cfg, cube, schools, wh))` per
    comparison; a comparison whose compile raises `pipeline.SQL_ERRORS` is left
    out.
  - `apply_rekeys(path: Path, cfg: ViewConfig, rekeys: list[Rekey], *, results_dir: Path, run_json: Path) -> None`:
    writes in this order: every decision's `fingerprints.measure` in the
    validation file (all or none: on any failure restore the file's original
    text with `config.replace_text`), then `latest.set_measure` per rekey, then
    `results.set_run_measures(run_json, {id: new})`. Decisions are read raw with
    `yaml.safe_load` and written with `config.write_decision`.
  - `rekey_lines(rekeys: list[Rekey], path: Path) -> list[str]`: 1 line per
    comparison naming it and its decision ids, then 1 line saying to commit
    `<path>` as a validation-file change. Empty list for no rekeys.
- Produces, in `latest.py`:
  `set_measure(results: Path, comparison_id: str, value: str) -> bool` (writes
  `data["measures"][comparison_id]`; False when the result file is missing or
  unreadable, as `add_formula_check` treats them).
- Produces, in `results.py`:
  `set_run_measures(run_json: Path, values: dict[str, str]) -> None` (updates
  the JSON's `measure_fingerprints` in place) and
  `saved_decisions_fingerprint(cfg: ViewConfig, cache_root: Path) -> str` (the
  latest `run.json`'s `decisions_fingerprint`, "" when none).

- [ ] **Step 1: Write the failing tests** in `test_validate.py` (build
      `ViewConfig`/`Latest` objects directly; load a small YAML through
      `config.load_view_config` for the write tests):
  - `test_find_rekeys_rekeys_a_current_comparison_whose_reading_changed`: saved
    `m-old`, today `m-new`, not stale, 1 formula decision with `kinds` and
    `measure: m-old` → `[Rekey("c1", "m-old", "m-new", ("f1",))]`.
  - `test_find_rekeys_skips_a_comparison_that_is_not_current`: same,
    `stale={"c1": "Cube's SQL changed"}` → `[]`.
  - `test_find_rekeys_leaves_a_decision_on_another_measure`: decision
    `measure: m-other` → rekey with `decisions=()`.
  - `test_find_rekeys_fills_a_result_with_no_measure`: saved missing → rekey
    with `old=""`, `decisions=()`.
  - `test_find_rekeys_skips_old_rule_and_cause_decisions`: a formula decision
    with no `kinds`, and a cause decision, are never listed.
  - `test_apply_rekeys_changes_only_the_measure`: after the call, reloading the
    file gives the decision `measure: m-new`, and every other key of every
    decision (call, reason, task, answer, kinds, sheet) and every other decision
    equal before and after; the latest result and `run.json` hold `m-new`.
  - `test_apply_rekeys_writes_no_result_when_the_file_write_fails` (monkeypatch
    `config.write_decision` to raise on the second decision: the file text
    equals the original and the result file is unchanged).
  - `test_a_failed_result_write_is_repaired_by_the_next_find`: file re-keyed,
    result still `m-old` → `find_rekeys` returns a rekey with `decisions=()` and
    `new="m-new"`, so the result is refreshed.
  - In `test_pipeline_slices.py`:
    `test_measure_and_cube_fingerprints_read_one_compiled_query`: with a
    recording fake Cube, `expanded_fingerprints` and `measure_fingerprint` for
    one comparison (with cuts) compile the same query dict
    (`cell_query(view, comparison, {})`).
- [ ] **Step 2: Run**
      `uv run --with duckdb pytest tests/scripts/cube_validation/test_validate.py tests/scripts/cube_validation/test_pipeline_slices.py -q`.
      Expected: FAIL on import of `validate`.
- [ ] **Step 3: Implement** the functions above. Module docstring: the re-key
      rule and its 2 limits (from the spec's _The re-key_), per
      `.claude/rules/comments.md`.
- [ ] **Step 4: Run** the suite. Expected: all pass.
- [ ] **Step 5: Commit**
      `feat(cube-validation): re-key formula fingerprints when only the reading changed`.

### Task 4: The `validate` command

**Files:**

- Modify: `scripts/cube_validation/cli.py` (parser, `_dispatch`, new
  `_validate`, module docstring's command list),
  `scripts/cube_validation/validate.py` (new `should_sort`, `rekey_step`)
- Test: `tests/scripts/cube_validation/test_validate_command.py` (imports
  `fakes`, `_file`, `YML` and helpers from `.test_cli`)

**Interfaces:**

- Consumes: Task 1's `_compare_in`, `_sort_in`, `_sort_check`; Task 2's
  `sort.inputs_digest`, `sort.INPUTS_KEY`; Task 3's functions.
- Produces:
  - `validate.should_sort(cfg: ViewConfig, run: RunResult, run_json: Path, *, base: Path, explanations: Path, sorted_on: dict) -> bool`:
    False only when `sort.checked_sort(run, run_json, cfg.decisions, base)`
    passes and the saved `sort.json`'s `INPUTS_KEY` equals
    `inputs_digest(run, explanations, sorted_on)`. A `pipeline.Refusal` from the
    check means True.
  - `validate.rekey_step(path: Path, cfg: ViewConfig, own: ViewConfig, *, cube: Cube, wh: Warehouse, cache_root: Path, now: datetime) -> list[Rekey]`:
    when `verdicts.from_production(cfg, own)` is False prints 1 line and returns
    `[]`; otherwise reads `latest.read_all`, runs `results.stale_comparisons`
    and `today_measures` on the confirmed comparisons with a result,
    `find_rekeys`, `apply_rekeys` (needs the latest `run.json`; with none, it
    writes nothing and returns `[]`), prints `rekey_lines`, returns the rekeys.
    Runs inside `wh.budget(args.max_usd)`.
  - `cli._validate(args, cfg, own, known) -> int`: in 1
    `_cube_session(args, known)`:
    1. heading `== Re-key ==`, `rekey_step`;
    2. heading `== Compare ==`, `run = _compare_in(...)` (a refusal ends the
       command with exit 1 and `refused at compare: <why>` on stderr);
    3. when `run` is not None: `rekey_step` again;
    4. heading `== Decisions ==` and `_reapply(cfg, path, known=known)` when
       `results.saved_decisions_fingerprint(cfg, root) != decisions.decisions_fingerprint(cfg.decisions)`
       (reload `cfg` from the file first: steps 1 and 3 may have rewritten it);
    5. heading `== Sort ==`: `_sort_check(cfg, own)(served tree)` then
       `_sort_in(..., trace=False, comparisons=None, explanations=True)` when
       `run is not None` or `should_sort(...)`; otherwise print
       `Nothing to sort: the saved sort read the same run, explanations and Cube; run \`sort\`
       to force one.`;
    6. heading `== Cube Cloud ==`: Task 5's step (until Task 5, nothing). Each
       step's refusal is printed as `refused at <step>: <why>` and returns 1.
  - Parser: `validate` takes the validation file, `fact_dataset`, `--moment`,
    `--resume`/`--restart`, `--comparison` (dest `only`)/`--all` (dest `every`),
    `email`, `local_main_flag`, `max_usd`, exactly as `compare` defines them.

- [ ] **Step 1: Write the failing tests** in `test_validate_command.py`:
  - `test_validate_compares_then_sorts_on_one_cube` (fresh file: exit 0, a
    `run.json` and a `sort.json` beside it, and the fake Cube's `meta` was asked
    by the sort after the compare's compiles; `make_cube` called once).
  - `test_validate_skips_the_sort_when_nothing_changed` (run `validate` twice;
    the second prints `Nothing to sort` and runs no BigQuery query whose SQL
    contains `-- outer`).
  - `test_validate_sorts_after_an_explanation_changed` (between 2 runs, write a
    file under the explanations folder: the second sorts).
  - `test_validate_applies_changed_decisions_before_sorting` (between 2 runs,
    hand-add a `deliberate` decision: the second exits 0, prints the
    `Re-applied decisions` line, and does not refuse with `reapply it`).
  - `test_validate_stops_before_the_sort_when_compare_refuses` (every comparison
    skipped, e.g. a member the fake Cube dropped: exit 1, stderr
    `refused at compare`, no `sort.json`).
  - `test_validate_without_a_cube_refuses_before_comparing`
    (`monkeypatch.delenv("CUBE_REST_URL")`: exit 1, no BigQuery query ran).
  - `test_validate_rekeys_before_comparing`: compare once, write a formula
    decision with `kinds` and the saved measure, then change how the measure is
    read (monkeypatch `pipeline.measure_fingerprint` to return a new value):
    `validate` exits 0, the file's decision holds the new value, and `sort.json`
    lists no re-confirm for it.
  - `test_should_sort_is_true_for_a_narrowed_saved_sort` (call
    `validate.should_sort` on a `sort.json` without `INPUTS_KEY`).
- [ ] **Step 2: Run** the new file. Expected: FAIL (`validate` is no command).
- [ ] **Step 3: Implement** `should_sort`, `rekey_step`, `_validate`, the
      parser, the dispatch branch, and the module docstring line.
- [ ] **Step 4: Run** the suite. Expected: all pass.
- [ ] **Step 5: Commit** `feat(cube-validation): add the validate command`.

### Task 5: The deployed check

**Files:**

- Modify: `scripts/cube_validation/validate.py`,
  `scripts/cube_validation/cli.py` (`_validate` step 6)
- Test: `tests/scripts/cube_validation/test_validate.py`

**Interfaces:**

- Produces, in `validate.py`:
  - `DEPLOYED_FILE = "deployed.json"`
  - `@dataclass(frozen=True) class Deployed: cube_host: str; tree: str; same: tuple[str, ...]; differs: tuple[str, ...]; cannot_compile: tuple[tuple[str, str], ...]`
  - `deployed_check(cfg: ViewConfig, comparisons: list[Comparison], *, local: Cube, cloud: Cube, schools: set[str], cloud_host: str, tree: str) -> Deployed`:
    per comparison compiles `cell_query(cfg.view, c, {})` and, with `rows`,
    `row_query(cfg.view, c)` through `pipeline._cube_sql` (no expansion, no
    BigQuery) on both Cubes, and compares
    `decisions.sql_fingerprint(cube_client.sort_school_filters(sql))`. A
    `CubeError`, `CubeRefusal` or `pipeline.Refusal` on the cloud side is
    `cannot_compile` with `str(exc)`; on the local side the comparison is left
    out.
  - `deployed_lines(d: Deployed) -> list[str]`: 1 summary line naming the host
    (`Cube Cloud (<host>) compiles N of M comparisons the same.`), then 1 line
    per differing and per uncompilable comparison.
  - `write_deployed(run_json: Path, d: Deployed) -> None`: JSON beside
    `run.json`: host, tree, and ids only (reasons are not written).
  - `deployed_step(...)` in `cli._validate`: runs only when `args.local_main`,
    `verdicts.from_production(cfg, own)`, `CUBE_REST_URL` and `CUBE_API_SECRET`
    are set, and `_cube_host() == verdicts.PRODUCTION_CUBE_HOST`; otherwise
    prints `Cube Cloud not checked: <why>` (without `--local-main`:
    `Cube Cloud was queried directly; main's model was not checked.`).
    Comparisons: the confirmed ones in the run, not in `run.missing`, not
    skipped. Any exception (catch `Exception`) prints
    `Cube Cloud not checked: <type>: <message>` and the command still exits 0.
    `schools` from `network_schools(wh)` (1 small query, as `compare` runs).

- [ ] **Step 1: Write the failing tests** in `test_validate.py` (2 fake Cubes;
      reuse `FakeCube` from `.test_cli`):
  - `test_deployed_check_finds_the_same_sql`.
  - `test_deployed_check_lists_a_comparison_compiled_differently` (cloud fake
    with a different `exprs` for the measure).
  - `test_deployed_check_lists_a_member_cloud_cannot_compile` (cloud fake
    `dropped={...}`: `cannot_compile` holds the id and Cube's reason).
  - `test_deployed_file_holds_ids_only` (no reason text, no SQL in the JSON).
  - In `test_validate_command.py`: `test_deployed_check_never_fails_the_command`
    (`--local-main` path is replaced by monkeypatching `cli._local_main_session`
    to yield the fake Cube with a `{commit, tree}` source; cloud fake raises
    `CubeError` on every compile: exit 0, stdout `Cube Cloud not checked` or the
    cannot-compile lines, verdicts file written as before), and
    `test_deployed_check_is_skipped_without_local_main` (stdout names it).
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the suite. Expected: all pass.
- [ ] **Step 5: Commit**
      `feat(cube-validation): report whether Cube Cloud serves the validated model`.

### Task 6: Code comments and docstrings from the ledger

**Files:**

- Modify: the `scripts/cube_validation/*.py` files named by ledger entries
  marked `code: ..., to write` (25 entries, plus the 6 "already there" entries
  that note a part still to write), and `config.py`'s field comments.
- Test: the suite (docstrings change no behavior).

- [ ] **Step 1:** List them:
      `rg -n "to write" docs/superpowers/specs/2026-12-10-cube-validation-validate-command-rule-ledger.md | rg "code:"`
      plus `rg -n "still to write|part still" <ledger>`.
- [ ] **Step 2:** Write each at its landing, in the content test of
      `.claude/rules/comments.md`: the constraint and the why, no counts, no
      history, no issue numbers in a docstring a caller reads.
- [ ] **Step 3:** Fix the ledger's "Looks wrong or stale" items 5 and 6 where
      they are docstrings (`config.py` module docstring and `_asana_gid`,
      `cli.py` validation-file help, `explain.py` module docstring: say the
      file's key, not `<view>`). Item 1 to 4 and 7 are fixed by Tasks 7 and 8 as
      the text moves.
- [ ] **Step 4:** Run the suite. Expected: all pass.
- [ ] **Step 5: Commit**
      `docs(cube-validation): move the skill's tool descriptions into docstrings`.

### Task 7: The guide

**Files:**

- Modify: `docs/guides/cube-validation.md`
- Test: `uv run --group docs mkdocs build` (passes today; no new warning).

- [ ] **Step 1:** Write each ledger entry marked `guide: ..., to write`,
      including the 3 new headings ("Which moment each side reads", "Explaining
      a cluster", "Writing a sheet query").
- [ ] **Step 2:** Add `validate` to "The steps" and "Running without Cube Cloud"
      in place of "run `compare`, then `sort`"; keep `compare` and `sort` as the
      narrow commands. Add the re-key (what it does and its 2 limits) under
      "Decisions", and replace "Not checked: that Cube Cloud deployed the
      validated commit" with what the deployed check reports and that it never
      holds verdicts.
- [ ] **Step 3:** Correct the ledger's stale items 1 to 4 wherever the guide
      states them.
- [ ] **Step 4:** Build the docs;
      `trunk check --force --no-fix docs/guides/cube-validation.md </dev/null`
      (binary `/workspaces/teamster/.trunk/tools/trunk`, cwd the worktree).
      Expected: build passes, no lint finding but formatting.
- [ ] **Step 5: Commit**
      `docs(cube-validation): carry the skill's rationale into the guide`.

### Task 8: The runbook

**Files:**

- Modify: `.claude/skills/cube-validation/SKILL.md`

- [ ] **Step 1:** Rewrite the skill in the spec's shape (_The runbook's shape_):
      front matter unchanged; "Who owns what" (cube-builder vs cube-validation,
      pointing at "2 checks: build check and validation" in
      `docs/guides/cube-dashboard-build.md`); then every ledger entry marked
      `skill:` under its section, merged where 2 rules say 1 thing about 1 step,
      meaning kept; each `+ skill pointer` as 1 line "Read `<file>` `<symbol>`
      before `<step>`". Step 5 is `validate <file> --local-main`, with `compare`
      and `sort` named for their narrow uses. The runner recipe says a
      `--local-main` run keeps `CUBE_REST_URL` set to get the deployed check.
- [ ] **Step 2:** Self-check against the ledger: for every entry with a `skill:`
      landing, its rule is in the new file (script it: list the entry ids, and
      note for each the new line that carries it, in the commit message body
      only as a count).
- [ ] **Step 3:**
      `trunk check --force --no-fix .claude/skills/cube-validation/SKILL.md </dev/null`.
- [ ] **Step 4: Commit** `docs(cube-validation): cut the skill to a runbook`.

### Task 9: The hand-off and the other text that names the loop

**Files:**

- Modify: `.claude/skills/cube-builder/SKILL.md`,
  `docs/guides/cube-dashboard-build.md`, `scripts/CLAUDE.md` (the
  `cube_validation/` row)

- [ ] **Step 1:** `cube-builder`: a "Who owns what" opening matching the
      runbook's; a last _Plan_ step to start wave 1 with the `cube-validation`
      runbook once the plan is approved and the wave issues are open; where it
      runs the production check after a merge, `validate` in place of `compare`
      and `sort`. _Close-out_ step 4 stays.
- [ ] **Step 2:** `cube-dashboard-build.md` (overview step 7, "2 checks", the
      wave steps) and the `scripts/CLAUDE.md` row: `validate` where they say
      `compare` and `sort`; add `validate` to the row's command list.
- [ ] **Step 3:** Search for other copies:
      `rg -n "compare.{0,40}sort|sort after|then .sort" .claude docs/guides CLAUDE.md src/cube/CLAUDE.md scripts/CLAUDE.md`
      and update each that tells the reader to run both.
- [ ] **Step 4:** Build the docs and lint the changed markdown.
- [ ] **Step 5: Commit**
      `docs(cube): say where cube-builder hands off to cube-validation`.

### Task 10: Ledger review

**Files:** none unless the review finds gaps.

- [ ] **Step 1:** Dispatch a fresh reviewer (capable model) with the ledger, the
      old skill (`git show 23c0fa7371:.claude/skills/cube-validation/SKILL.md`)
      and the branch diff: every "to write" landing exists, every line that left
      the skill has its landing, no rule's meaning changed.
- [ ] **Step 2:** Fix what it finds, in the commit of the file it touches (new
      commit `docs(cube-validation): restore rules the ledger review found`).

### Task 11: Finish

- [ ] **Step 1:** `git fetch origin main && git merge origin/main`; resolve any
      conflict per the `resuming-a-branch` skill.
- [ ] **Step 2:** Suite; docs build; `trunk check --force --no-fix` over the
      changed `.md`/`.yml` files (existing paths only).
- [ ] **Step 3:** Push; open the PR from `.github/pull_request_template.md` with
      `Closes #6716`, the deviations above, and a "Needs the analyst's go" list:
      the live test that Cube Cloud and a local server compile the same SQL
      (compiles only), and 1 live `validate --local-main` run on a file the
      analyst names.
- [ ] **Step 4:** Post 1 comment on #6716 with the side findings: the ledger's
      stale items not fixed here, the 2 still-parked items, and anything found
      during the build.
