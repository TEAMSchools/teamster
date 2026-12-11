# Cube validation: keep decisions through unchanged causes — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** A validation decision stays standing while its cause is unchanged: a
cause decision holds on its explanation, a formula decision holds on the kind of
difference and the 2 formulas, and a decision that does re-open is approved
again through `decide`, whoever made the call.

**Architecture:** The hold rules live in `decisions.py` (pure). `compare` saves
one new value per comparison, the Cube measure's own fingerprint, beside the
existing SQL fingerprints and outside the checkpoint fingerprint.
`answers.approved_decisions` writes and re-approves decisions; `sort` adds 2
local printouts (causes no row carries, counts that moved). No `Decision` field
is added: every new value sits in the `fingerprints` mapping, so every committed
file loads and hashes as it does today.

**Tech Stack:** Python 3.14, `uv`, pytest (`--with duckdb`), PyYAML. No new
dependency.

**Spec:**
`docs/superpowers/specs/2026-12-10-cube-validation-keep-decisions-design.md`.
Read it before Task 1. Issue: `Refs #6716` (proposals 1 and 2 only).

## Global Constraints

- Scope is proposals 1 and 2. No `validate` command, no runbook restructure of
  `SKILL.md` (proposals 3 and 4).
- Do not edit `scripts/cube_validation/verdicts.py`. The #6704 gates
  (`not_production`, `sorted_elsewhere`, `formula_checked_elsewhere`) stay as
  they are.
- Do not edit anything under `src/cube/validation/`. Every decision there loads
  without an edit, and no command rewrites a committed decision on its own: only
  `decide`, `record-answers` and a hand edit write one.
- Add no field to `config.Decision` (`decisions.decisions_fingerprint` hashes
  every field). Do not change what `pipeline.expanded_fingerprints` returns or
  what `pipeline.checkpoint_fingerprint` hashes: a saved result must not read
  "never compared" after this change.
- No new count reaches anything committed or posted. New counts go to the
  terminal and `sort.json` only. `sort.POSTED_VERSION`, `sort.FORMULA_LABEL` and
  `sort.MATCHED_LABEL` do not change.
- The kind names are exactly `all_rows_matched` and `not_all_rows_matched`.
- `.claude/skills/cube-validation-answers/SKILL.md` (the owner's session) does
  not change.
- Tests: one per rule, in `test_decisions.py`, `test_answers.py`,
  `test_sort.py`, `test_config.py`, `test_report.py` and
  `test_pipeline_slices.py`. Write no cli-level copy of a rule. A test that
  asserts removed behavior (the `sql` state, the `formula_cells` digest, the
  refusal on an answered decision) is deleted or rewritten to the new rule,
  never kept passing with a shim.
- Run everything from the worktree root,
  `/workspaces/teamster/.claude/worktrees/cristinabaldor/feat/claude-cube-validation-keep-decisions`.
  Tests: `uv run --with duckdb pytest tests/scripts/cube_validation/<file> -q`.
  Never bare `uv run pytest`, never bare `python`.
- Commits: `git add -u` (name a new file explicitly), message written to
  `<your session scratchpad>/commit-msg-<slug>.txt`, then
  `git commit -F <that file>`. Conventional commits,
  `feat(cube-validation): ...`. End each message with
  `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`.
- Comments and docstrings keep the constraint and the why
  (`.claude/rules/comments.md`): no history, no counts, no "was".
- Test data names no real person and holds no real id.

## Review Focus

Inputs the spec implies and a happy-path test would miss. Each is pinned to a
task's test.

1. **A file saved before this change.** A `run.json` with no
   `measure_fingerprints` or `reconfirm_why`, a result with no `measures`, a
   `sort.json` with no `counts`: each still loads, and an old-rule formula
   decision still applies to it. Tasks 2 and 9.
2. **A hand-edited `kinds`.** An unknown name, an unsorted pair, an empty
   string, or `kinds` on a decision that is not a formula decision: the loader
   refuses. Task 3.
3. **A cause decision on a comparison this run did not compare** (unconfirmed,
   skipped, stale, or its explanation failed to run). It must not print "no rows
   carry this cause". Task 8.
4. **A `domain_owner` re-approval whose entry reuses an id the file has.** It
   refuses with "pick a new id" and writes nothing. Task 5.
5. **`definitions:` added or removed after a formula decision.** Added after:
   the decision holds. Removed or reworded after the decision recorded one: it
   reads re-confirm. Task 3.

## File Structure

| File                                      | Change                                                                                                                      |
| ----------------------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| `scripts/cube_validation/decisions.py`    | The hold rules: `cause_state`, the formula helpers, `apply`, `Applied.reconfirm_why`                                        |
| `scripts/cube_validation/config.py`       | Loader accepts `kinds` and `answer:` on a formula decision; `write_decision(..., replaces=)`                                |
| `scripts/cube_validation/pipeline.py`     | `measure_fingerprint`; `Sides.measures`                                                                                     |
| `scripts/cube_validation/compare.py`      | Saves each comparison's measure fingerprint in its result                                                                   |
| `scripts/cube_validation/results.py`      | Carries `measure_fingerprints` and `reconfirm_why` through `run.json`; passes `formulas` to apply                           |
| `scripts/cube_validation/report.py`       | `RunResult.measure_fingerprints`; the "To re-confirm" lines; `owner_questions` skips an answered formula                    |
| `scripts/cube_validation/answers.py`      | `approved_decisions` (formula fingerprints, in-place re-approval, id swap, `owner`), `replaced`, `written_line`, `answered` |
| `scripts/cube_validation/sort.py`         | `_STALE`, `mark_decided`, `no_row_causes`, the count helpers, `sort_run` wiring                                             |
| `scripts/cube_validation/cli.py`          | `_decide` and `_record_answers` wiring only                                                                                 |
| `.claude/skills/cube-validation/SKILL.md` | Rule text in steps 5 to 7                                                                                                   |
| `docs/guides/cube-validation.md`          | "A formula difference" and "Decisions"                                                                                      |
| `tests/scripts/cube_validation/test_*.py` | One test per rule, as each task lists                                                                                       |

## Names every task shares

| Name                                                        | Where                 | Meaning                                                                                                                       |
| ----------------------------------------------------------- | --------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| `FORMULA_KINDS = "kinds"`                                   | `config.py`           | A formula decision's `fingerprints` key                                                                                       |
| `KIND_NAMES = ("all_rows_matched", "not_all_rows_matched")` | `config.py`           | The 2 kinds, in the order a decision writes them                                                                              |
| `fingerprints.kinds`                                        | decision YAML         | One string: the kinds, sorted, joined by `,`                                                                                  |
| `fingerprints.measure` / `.sheet` / `.definitions`          | decision YAML         | Cube measure fingerprint / `rebuild_check.fingerprint` / digest of `definitions:` (key left out when the comparison has none) |
| `formulas: dict[str, dict[str, str]]`                       | `apply` arg           | Per comparison id, the current `{measure, sheet, definitions}`; an empty value's key is left out                              |
| `Applied.reconfirm_why: dict[str, str]`                     | `decisions.py`        | Decision id to why it reads re-confirm                                                                                        |
| `"owner": true`                                             | `approved.json` entry | The call is the owner's, relayed by the analyst                                                                               |

A formula decision with no `kinds` key is an **old-rule** decision.

---

### Task 1: A cause decision holds on its explanation alone

**Files:**

- Modify: `scripts/cube_validation/decisions.py` (`Applied` 28-42, `cause_state`
  168-198, the cause branch of `apply` 276-285, the `group` and `all_groups` SQL
  checks 309-317 and 386-394, the module docstring)
- Modify: `scripts/cube_validation/sort.py` (`_STALE` 656-659, `mark_decided`
  754-771)
- Modify: `scripts/cube_validation/answers.py` (the cause path of
  `approved_decisions` 1342-1388)
- Modify: `scripts/cube_validation/results.py` (`_run_from_json` 811-861)
- Test: `tests/scripts/cube_validation/test_decisions.py`, `test_sort.py`,
  `test_answers.py`

**Interfaces:**

- Produces:
  `decisions.cause_state(d: Decision, explanation: str, unchanged: Iterable[str] = ()) -> str`,
  returning `"holds"` or `"explanation"` (the `current` parameter and the
  `"sql"` state are gone).
- Produces: `Applied.reconfirm_why: dict[str, str]` and the reason constants
  `decisions.NO_EXPLANATION = "it records no explanation"`,
  `decisions.SQL_CHANGED = "the SQL changed"`,
  `decisions.NOT_IN_RUN = "its comparison is not in the run; compare it"`.
- Produces: a new cause decision's `fingerprints` is `{"explanation": <fp>}`
  only.

- [ ] **Step 1: Write the failing tests**

In `test_decisions.py`, replace `test_cause_state_names_what_changed` and
`test_apply_reconfirms_a_cause_decision_whose_sql_changed_or_has_no_explanation`
with:

```python
def test_cause_state_reads_the_explanation_only():
    d = _cause()

    assert cause_state(d, "p1") == "holds"
    assert cause_state(d, "p2") == "explanation"
    assert cause_state(_cause(fingerprints={}), "p1") == "explanation"
    # An edit that left the cause's rows alone keeps a decision made before it.
    assert cause_state(d, "p2", ["p0", "p1"]) == "holds"


def test_a_cause_decision_holds_through_changed_sql():
    moved = _cause(fingerprints={"cube": "old", "dashboard": "old", "explanation": "p1"})
    new = _cause("c2", fingerprints={"explanation": "p1"})
    bare = _cause("c3", fingerprints=dict(FP))

    applied = apply([moved, new, bare], [_group()], {"enrollment": FP})
    elsewhere = apply([new], [], {})

    assert applied.causes == [moved, new] and applied.reconfirm == [bare]
    assert applied.reconfirm_why == {"c3": "it records no explanation"}
    # A comparison the run did not compare re-opens no cause decision.
    assert elsewhere.causes == [new] and elsewhere.reconfirm == []
```

In `test_decisions.py`, add to `test_changed_sql_asks_to_reconfirm` and
`test_missing_current_fingerprint_reconfirms` one assertion each:
`applied.reconfirm_why == {"d1": "the SQL changed"}` and
`applied.reconfirm_why == {"d1": "its comparison is not in the run; compare it"}`.

In `test_sort.py`, beside
`test_a_split_group_stays_undecided_until_both_causes_are_decided`:

```python
def test_a_cause_decision_decides_its_item_through_changed_sql(tmp_path):
    run = _fp_run(_groups("Newark"))
    run.fingerprints = {"enrollment": {"cube": "c2", "dashboard": "d2"}}
    (key,) = open_items(run)
    explanation = _explanation_file(tmp_path)
    item = _item(key, explanation, ("cube", NO_SECTION, 30))
    d = _cause_decision("a", NO_SECTION, explanation=explanation["fingerprint"])

    mark_decided(run, [item], [d], note=True)

    assert item["decided"] is True
    assert item["decisions"] == {f"cube: {NO_SECTION}": "a"}
    assert item["evidence"] == ["proof line"]
```

In `test_answers.py`, change the expected `fingerprints` of
`test_an_explained_group_becomes_a_decision_on_its_cause` and
`test_a_cause_decision_on_a_changed_explanation_is_re_approved` to
`{"explanation": "p1"}`.

- [ ] **Step 2: Run them to see them fail**

Run:
`uv run --with duckdb pytest tests/scripts/cube_validation/test_decisions.py tests/scripts/cube_validation/test_sort.py tests/scripts/cube_validation/test_answers.py -q 2>&1 | tail -n 15`
Expected: the tests above FAIL (`cause_state` takes 3 positional arguments;
`Applied` has no `reconfirm_why`).

- [ ] **Step 3: Implement**

- `cause_state`: drop `current` and the SQL comparison; keep the `unchanged`
  rule.
- `Applied`: add `reconfirm_why: dict[str, str] = field(default_factory=dict)`.
  Every `applied.reconfirm.append(d)` in `apply` also sets
  `applied.reconfirm_why[d.id]`.
- `apply`, cause branch: a cause decision with `fingerprints.explanation` goes
  to `causes`; one without goes to `reconfirm` with `NO_EXPLANATION`. It reads
  no SQL fingerprint.
- `apply`, `group` and `all_groups` checks: the reason is `NOT_IN_RUN` when the
  run has no fingerprints for the comparison, else `SQL_CHANGED`. (The formula
  branch is Task 3.)
- `results._run_from_json`: read `applied.get("reconfirm_why", {})`.
- `sort._STALE`: delete the `sql` entry. `mark_decided`: call the new
  `cause_state`; drop the unused `current`.
- `answers.approved_decisions`, cause path: a new decision and a re-approved one
  both get `"fingerprints": {"explanation": explanation}`. Keep the existing
  "the run has no fingerprints for" refusal. Do not touch the `found.answer`
  refusal yet (Task 5).
- Bring the `decisions.py` module docstring and the `apply` and `mark_decided`
  docstrings in line with the rule.

- [ ] **Step 4: Run the 3 files, then the whole folder**

Run:
`uv run --with duckdb pytest tests/scripts/cube_validation -q 2>&1 | tail -n 15`
Expected: PASS. A remaining failure that asserts the removed `sql` state is
rewritten to the new rule or deleted; any other failure is a bug in Step 3.

- [ ] **Step 5: Commit**

`feat(cube-validation): hold a cause decision on its explanation alone`

---

### Task 2: A result records the Cube measure's own fingerprint

**Files:**

- Modify: `scripts/cube_validation/pipeline.py` (`Sides` 596-676, new function
  beside `measure_expression` 974)
- Modify: `scripts/cube_validation/compare.py` (`_Plan` ~283, `_plan` 323-398,
  the line `sides.fingerprints[comparison.id] = plan.fingerprints` at 446)
- Modify: `scripts/cube_validation/report.py` (`RunResult` ~74)
- Modify: `scripts/cube_validation/results.py` (`compose_run` 575-630,
  `_run_from_json`)
- Test: `tests/scripts/cube_validation/test_pipeline_slices.py`, `test_sort.py`

**Interfaces:**

- Produces:
  `pipeline.measure_fingerprint(cfg: ViewConfig, comparison: Comparison, cube: Cube) -> str`:
  `decisions.sql_fingerprint(sort_school_filters(measure_expression(sql, cfg.view, comparison.measure)))`
  where `sql` is
  `cube.compiled({"measures": [member_name(cfg.view, comparison.measure)]}).sql`.
- Produces: `Sides.measures: dict[str, str]` (comparison id to that
  fingerprint), saved under the JSON key `"measures"`.
- Produces: `RunResult.measure_fingerprints: dict[str, str]`, saved in
  `run.json` under that name.

- [ ] **Step 1: Write the failing tests**

In `test_pipeline_slices.py`:

```python
class _Cube:
    def __init__(self, sql):
        self._sql = sql

    def compiled(self, query):
        assert query == {"measures": ["v.avg_ada"]}
        return SimpleNamespace(sql=self._sql)


def test_the_measure_fingerprint_follows_the_measure_s_own_expression():
    from cube_validation.config import ViewConfig

    cfg, c = ViewConfig("v", "d.f", []), Comparison("ada", "avg_ada")

    a = pipeline.measure_fingerprint(cfg, c, _Cube("SELECT avg(x) `v__avg_ada` FROM t"))
    moved = pipeline.measure_fingerprint(
        cfg, c, _Cube("select   avg(x) `v__avg_ada`\nFROM other_table")
    )
    other = pipeline.measure_fingerprint(cfg, c, _Cube("SELECT sum(x) `v__avg_ada` FROM t"))

    # A view edit under the measure changes Cube's SQL, not the measure.
    assert a == moved and a != other


def test_a_slice_keeps_its_measure_fingerprint_outside_the_sql_fingerprints():
    sides = _slice()
    (cid,) = sides.fingerprints
    before = dict(sides.fingerprints[cid])
    sides.measures[cid] = "m1"

    saved = sides.to_json()

    assert pipeline.Sides.from_json(saved).measures == {cid: "m1"}
    # What `checkpoint_fingerprint` hashes is unchanged.
    assert saved["fingerprints"][cid] == before
    del saved["measures"]
    assert pipeline.Sides.from_json(saved).measures == {}
```

If `_slice()` holds more than one comparison, take the first id instead of
unpacking.

In `test_sort.py` (it has `_run()`):

```python
def test_a_run_saved_before_measure_fingerprints_and_reasons_still_loads():
    from cube_validation import results

    run = _run()
    run.measure_fingerprints = {"enrollment": "m1"}
    run.applied.reconfirm_why = {"d1": "the SQL changed"}

    data = json.loads(results._run_json(run))
    again = results._run_from_json(data)
    del data["measure_fingerprints"], data["applied"]["reconfirm_why"]
    old = results._run_from_json(data)

    assert again.measure_fingerprints == {"enrollment": "m1"}
    assert again.applied.reconfirm_why == {"d1": "the SQL changed"}
    assert old.measure_fingerprints == {} and old.applied.reconfirm_why == {}
```

- [ ] **Step 2: Run them to see them fail**

Run:
`uv run --with duckdb pytest tests/scripts/cube_validation/test_pipeline_slices.py tests/scripts/cube_validation/test_sort.py -q 2>&1 | tail -n 15`
Expected: FAIL (`pipeline` has no `measure_fingerprint`; `Sides` has no
`measures`).

- [ ] **Step 3: Implement**

- `pipeline.measure_fingerprint` as the Interfaces block gives it.
- `Sides`: add `measures`, include it in `merge`'s name list and `to_json`; in
  `from_json` read `data.get("measures", {})`.
- `compare`: `_Plan` gets `measure: str`; `_plan` fills it with
  `measure_fingerprint(cfg, comparison, cube)`; beside the line at 446 set
  `sides.measures[comparison.id] = plan.measure`. `plan.fingerprints` keeps
  exactly `cube` and `dashboard`.
- `RunResult.measure_fingerprints: dict[str, str] = field(default_factory=dict)`;
  `compose_run` passes `measure_fingerprints=sides.measures`; `_run_from_json`
  reads `data.get("measure_fingerprints", {})`.

- [ ] **Step 4: Run the whole folder**

Run:
`uv run --with duckdb pytest tests/scripts/cube_validation -q 2>&1 | tail -n 15`
Expected: PASS. A fake Cube in an existing compare test that counts `compiled`
calls sees one more per comparison; update that count, nothing else.

- [ ] **Step 5: Commit**

`feat(cube-validation): save each comparison's measure fingerprint`

---

### Task 3: A formula decision holds by kind

**Files:**

- Modify: `scripts/cube_validation/config.py` (constants beside `MATCHED_ONLY`
  224-234, loader 782-800, the comments on `Decision.formula` 256-261)
- Modify: `scripts/cube_validation/decisions.py` (remove `formula_cells_hash`
  140-165; new helpers; the formula branch of `apply` 299-350; the `apply`
  signature and docstring)
- Modify: `scripts/cube_validation/results.py` (`compose_run` 563-570,
  `_apply_saved` 963-976)
- Test: `tests/scripts/cube_validation/test_decisions.py`, `test_config.py`

**Interfaces:**

- Consumes: `RunResult.measure_fingerprints`, `Sides.measures` (Task 2);
  `Applied.reconfirm_why`, `SQL_CHANGED`, `NOT_IN_RUN` (Task 1).
- Produces, all in `decisions.py`:
  - `kind_counts(diff: CellDiff) -> dict[str, int]`: `all_rows_matched` is
    `sum(diff.counts.values()) - diff.matched_only`, `not_all_rows_matched` is
    `diff.matched_only`; a kind at 0 is left out.
  - `definitions_digest(definitions: dict[str, str]) -> str`: `""` when empty,
    else the sha256 hex of `json.dumps(definitions, sort_keys=True)`.
  - `formula_current(comparisons: Iterable[Comparison], measures: dict[str, str]) -> dict[str, dict[str, str]]`:
    per comparison id, `measure` from `measures`, `sheet` from
    `rebuild_check.fingerprint`, `definitions` from `definitions_digest`; an
    empty value's key is left out.
  - `formula_fingerprints(diff: CellDiff, current: dict[str, str]) -> dict[str, str]`:
    what `decide` records,
    `{"kinds": ",".join(sorted(kind_counts(diff))), **current}`; `{}` when
    `current` lacks `measure` or `sheet`.
  - `formula_state(d: Decision, diff: CellDiff, sql: dict[str, str], current: dict[str, str]) -> str`:
    `""` when the decision holds, else the reason.
  - `apply(decisions, groups, fingerprints, gaps=(), cell_diffs=(), formulas: dict[str, dict[str, str]] | None = None) -> Applied`.
    The `diff_cells` parameter is removed.

`formula_state`, first failing check wins:

| Decision    | Check                                                                       | Reason                                                                             |
| ----------- | --------------------------------------------------------------------------- | ---------------------------------------------------------------------------------- |
| has `kinds` | `current` has no `measure`                                                  | `the saved result records no formula for the measure; compare again`               |
| has `kinds` | `measure` differs                                                           | `Cube's formula for the measure changed`                                           |
| has `kinds` | `sheet` differs                                                             | `the sheet's formula changed`                                                      |
| has `kinds` | decision has `definitions` and it differs from (or is missing in) `current` | `the comparison's definitions changed`                                             |
| old-rule    | `cube` or `dashboard` differs from `sql`                                    | `the SQL changed`                                                                  |
| both        | a run kind is not among the decision's kinds                                | `the difference is now of a kind it did not cover (<kinds, sorted, comma-joined>)` |

An old-rule decision's kinds are both when
`int(fingerprints.matched_only or 0) > 0`, else `all_rows_matched` only.
`formula_cells` is never compared.

In `apply`, a formula decision: the duplicate-claim `ValueError` first, as
today; then `NOT_IN_RUN` when the run has no fingerprints for its comparison;
then `no_longer_needed` when the run has no formula difference for it; then
`formula_state`.

- [ ] **Step 1: Write the failing tests**

In `test_decisions.py`, delete the tests of `formula_cells_hash` and of the
cell-set and count rules
(`test_a_formula_decision_quiets_its_diff_while_the_check_filed_no_more` through
`test_recorded_cells_leave_older_decisions_fingerprint_unchanged`, and the
helpers `_cell`, `CELLS`, `_hashed`), and
`test_a_formula_decision_reconfirms_when_sql_changed`. Keep `_checked`. Add:

```python
NOW = {"measure": "m1", "sheet": "s1", "definitions": "x1"}
KEPT = {"kinds": "all_rows_matched", **NOW}
MOVED = "the difference is now of a kind it did not cover (not_all_rows_matched)"


def _kinds(**fingerprints):
    return _formula(fingerprints={**KEPT, **fingerprints})


@pytest.mark.parametrize(
    ("decision", "diff", "now", "why"),
    [
        (_kinds(), FORMULA, NOW, ""),
        # More cells of a kind it covered re-open nothing.
        (_kinds(), dataclasses.replace(FORMULA, counts={"differs": 90}), NOW, ""),
        (_kinds(kinds="all_rows_matched,not_all_rows_matched"), _checked(2), NOW, ""),
        # `definitions:` written after the decision is no change to it.
        (_formula(fingerprints={k: v for k, v in KEPT.items() if k != "definitions"}),
         FORMULA, NOW, ""),
        (_kinds(), _checked(2), NOW, MOVED),
        (_kinds(), FORMULA, {**NOW, "measure": "m2"},
         "Cube's formula for the measure changed"),
        (_kinds(), FORMULA, {**NOW, "sheet": "s2"}, "the sheet's formula changed"),
        (_kinds(), FORMULA, {**NOW, "definitions": "x2"},
         "the comparison's definitions changed"),
        (_kinds(), FORMULA, {"measure": "m1", "sheet": "s1"},
         "the comparison's definitions changed"),
        (_kinds(), FORMULA, {"sheet": "s1", "definitions": "x1"},
         "the saved result records no formula for the measure; compare again"),
    ],
)  # fmt: skip
def test_a_formula_decision_holds_while_no_check_fails(decision, diff, now, why):
    # The run's SQL fingerprints are none the decision ever saw.
    applied = apply(
        [decision], [], {"enrollment": {"cube": "c9", "dashboard": "d9"}},
        cell_diffs=[diff], formulas={"enrollment": now},
    )  # fmt: skip

    if why:
        assert applied.reconfirm == [decision] and applied.open_cells == [diff]
        assert applied.reconfirm_why == {"f1": why}
    else:
        assert applied.quiet_cells == [(decision, diff)] and applied.reconfirm == []


def test_an_old_rule_formula_decision_holds_through_a_changed_cell_count():
    old = _formula(fingerprints={**FP, "formula_cells": "ab" * 32, "matched_only": "2"})
    more = dataclasses.replace(_checked(3), counts={"differs": 40})
    plain = _formula()

    held = apply([old], [], {"enrollment": FP}, cell_diffs=[more])
    stale = apply([old], [], {"enrollment": {**FP, "cube": "c2"}}, cell_diffs=[more])
    outside = apply([plain], [], {"enrollment": FP}, cell_diffs=[_checked(1)])

    assert held.quiet_cells == [(old, more)]
    assert stale.reconfirm_why == {"f1": "the SQL changed"}
    # With no recorded count it covered cells whose rows all matched, no other.
    assert outside.reconfirm_why == {"f1": MOVED}


def test_what_a_formula_decision_records():
    from cube_validation.config import Comparison, RebuildCheck

    words = {"dashboard": "codes ET, T", "cube": "codes T%"}
    check = RebuildCheck(fingerprint="s1", cells=None, matched_at="2026-10-27")
    defined = Comparison("ada", "avg_ada", rebuild_check=check, definitions=words)
    bare = Comparison("enrollment", "n", rebuild_check=check)

    current = formula_current([defined, bare], {"ada": "m1", "enrollment": "m2"})

    assert current == {
        "ada": {"measure": "m1", "sheet": "s1", "definitions": definitions_digest(words)},
        "enrollment": {"measure": "m2", "sheet": "s1"},
    }
    assert len(definitions_digest(words)) == 64
    assert definitions_digest(words) != definitions_digest({**words, "cube": "T"})
    assert formula_fingerprints(_checked(2), NOW) == {
        "kinds": "all_rows_matched,not_all_rows_matched", **NOW}  # fmt: skip
    # A result saved before the measure fingerprint: nothing to record.
    assert formula_fingerprints(FORMULA, {"sheet": "s1"}) == {}
```

Update the remaining `apply(...)` calls in this file that pass `diff_cells=`.

In `test_config.py`, beside `test_a_formula_decision_loads_its_recorded_cells`
(which stays, with `test_a_formula_decision_loads_its_recorded_check_cells`:
old-rule keys keep loading):

```python
@pytest.mark.parametrize(
    "kinds", ["all_rows_matched", "all_rows_matched,not_all_rows_matched"]
)
def test_a_formula_decision_loads_its_kinds(tmp_path, kinds):
    text = EXAMPLE + FORMULA_DECISION.replace(
        "{ cube: abc, dashboard: def }",
        f'{{ kinds: "{kinds}", measure: m1, sheet: s1 }}',
    )
    (*_, d) = load_view_config(_write(tmp_path, text)).decisions
    assert d.fingerprints == {"kinds": kinds, "measure": "m1", "sheet": "s1"}


@pytest.mark.parametrize(
    ("decision", "kinds", "match"),
    [
        (FORMULA_DECISION, "some_rows", "all_rows_matched"),
        (FORMULA_DECISION, "not_all_rows_matched,all_rows_matched", "all_rows_matched"),
        (FORMULA_DECISION, "", "all_rows_matched"),
        (CAUSE_DECISION, "all_rows_matched", "belongs to a formula decision"),
    ],
)
def test_bad_kinds_are_refused(tmp_path, decision, kinds, match):
    text = EXAMPLE + decision.replace("{ cube: abc", f'{{ kinds: "{kinds}", cube: abc')
    with pytest.raises(ConfigError, match=rf"fingerprints\.kinds: .*{match}"):
        load_view_config(_write(tmp_path, text))
```

Move `CAUSE_DECISION` above these tests if it is defined below them.

- [ ] **Step 2: Run them to see them fail**

Run:
`uv run --with duckdb pytest tests/scripts/cube_validation/test_decisions.py tests/scripts/cube_validation/test_config.py -q 2>&1 | tail -n 15`
Expected: FAIL (`apply` takes no `formulas`; names not defined).

- [ ] **Step 3: Implement**

- `config.py`: `FORMULA_KINDS` and `KIND_NAMES`. Loader: `kinds` belongs to a
  formula decision and must be a non-empty, comma-joined, sorted, duplicate-free
  list of `KIND_NAMES`; the refusal names both kinds and says `decide` writes
  it. `formula_cells` and `matched_only` keep loading under their present
  checks.
- `decisions.py`: the helpers and table above; remove `formula_cells_hash` and
  the `FORMULA_CELLS` import.
- `results.compose_run` and `results._apply_saved`: pass
  `formulas=decisions.formula_current(cfg.comparisons, <measures>)`, the
  measures being `sides.measures` and `saved.measure_fingerprints`; drop
  `diff_cells=`.
- `cli.py`: delete the `formula_cells_hash` import and the 2 arguments built
  from it in `_decide` (Task 4 puts the new one in; until then a formula item
  takes the run's SQL fingerprints only).
- Rewrite the comments on `Decision.formula`, `MATCHED_ONLY` and `FORMULA_CELLS`
  to the rule as it now stands.

- [ ] **Step 4: Run the whole folder**

Run:
`uv run --with duckdb pytest tests/scripts/cube_validation -q 2>&1 | tail -n 15`
Expected: PASS after deleting the `test_cli.py` tests that assert the
`formula_cells` digest or the count rule
(`grep -n "formula_cells\|formula_hashes" tests/scripts/cube_validation/test_cli.py`).
The `test_answers.py` ones go in Task 4.

- [ ] **Step 5: Commit**

`feat(cube-validation): hold a formula decision by kind of difference`

---

### Task 4: `decide` writes a formula decision's 4 fingerprints

**Files:**

- Modify: `scripts/cube_validation/answers.py` (`approved_decisions` signature
  1150-1157, docstring, the non-decidable branch 1281-1306)
- Modify: `scripts/cube_validation/cli.py` (`_decide` 871-894)
- Test: `tests/scripts/cube_validation/test_answers.py`

**Interfaces:**

- Consumes: `decisions.formula_current`, `decisions.formula_fingerprints` (Task
  3); `RunResult.measure_fingerprints` (Task 2).
- Produces:
  `approved_decisions(approved, loaded, fingerprints, existing=(), formulas: dict[str, dict[str, str]] | None = None) -> list[dict]`.
  `formulas` is per comparison what a new formula decision records
  (`formula_fingerprints`); `formula_cells` and `formula_hashes` are gone.
- Produces: a formula decision dict in the key order `id`, `comparison`,
  `formula`, `call`, `reason`, `task` (if any), `answer` (if any, Task 5),
  `fingerprints`.

- [ ] **Step 1: Write the failing tests**

In `test_answers.py`, delete
`test_a_formula_decision_records_the_cells_the_check_filed` and
`test_a_formula_decision_records_which_cells_it_covers`, pass
`formulas=FORMULAS` in
`test_approved_decisions_take_the_stub_and_the_run_fingerprints` and expect
`FORMULAS["ada"]` as its formula decision's fingerprints, and add:

```python
FORMULAS = {"ada": {"kinds": "all_rows_matched", "measure": "m1", "sheet": "s1"}}
FORMULA_ENTRY = {"id": "f", "call": "domain_owner", "reason": "r", "item": "ada:formula"}


def test_a_formula_decision_records_its_kind_and_formulas_and_no_sql():
    (f,) = approved_decisions([FORMULA_ENTRY], SORTED, FPS, formulas=FORMULAS)

    assert f == {"id": "f", "comparison": "ada", "formula": True,
                 "call": "domain_owner", "reason": "r",
                 "fingerprints": FORMULAS["ada"]}  # fmt: skip


def test_a_formula_decision_from_a_result_with_no_measure_fingerprint_refuses():
    with pytest.raises(
        AnswerError,
        match="'ada' records no formula for the measure; compare it again, then sort",
    ):
        approved_decisions([FORMULA_ENTRY], SORTED, FPS, formulas={"ada": {}})
```

- [ ] **Step 2: Run them to see them fail**

Run:
`uv run --with duckdb pytest tests/scripts/cube_validation/test_answers.py -q 2>&1 | tail -n 15`
Expected: FAIL (`approved_decisions` takes no `formulas`).

- [ ] **Step 3: Implement**

- `approved_decisions`: for `stub.get("formula")`, the decision's `fingerprints`
  is `formulas[comparison]`; when that is missing or empty, raise
  `AnswerError(f"{where}: the saved result of {comparison!r} records no formula for the measure; compare it again, then sort")`.
  A missing cut or filter is unchanged.
- `cli._decide`: build `formulas` from every `run.applied.open_cells` diff of
  kind `formula`, as
  `decisions.formula_fingerprints(diff, decisions.formula_current(cfg.comparisons, run.measure_fingerprints).get(diff.comparison_id, {}))`.

- [ ] **Step 4: Run the whole folder**

Run:
`uv run --with duckdb pytest tests/scripts/cube_validation -q 2>&1 | tail -n 15`
Expected: PASS. A `test_cli.py` test that decides a formula item needs its saved
result to carry `measures`; give its fixture one.

- [ ] **Step 5: Commit**

`feat(cube-validation): record kinds and both formulas on a formula decision`

---

### Task 5: One re-confirm rule in `decide`

Whoever made the call, the analyst approves the item again and `decide` rewrites
the decision. Nothing is deleted by hand.

**Files:**

- Modify: `scripts/cube_validation/answers.py` (`_file_cause` 1042-1056, the
  non-decidable branch, the cause path 1342-1378; new `replaced`,
  `written_line`)
- Modify: `scripts/cube_validation/config.py` (`write_decision` 1262-1334)
- Modify: `scripts/cube_validation/cli.py` (`_write_all` 801-810,
  `_check_claims` 826-849, `_decide` 895-911)
- Test: `tests/scripts/cube_validation/test_answers.py`, `test_config.py`

**Interfaces:**

- Consumes: Task 4's `approved_decisions`.
- Produces:
  `config.write_decision(path: Path, decision: dict[str, Any], *, replaces: str = "") -> None`.
  With `replaces`, the list item with that id is replaced by `decision`, whose
  id differs; a missing `replaces` item is a `ConfigError` naming it.
- Produces:
  `answers.replaced(decisions: list[dict], existing: Iterable[Decision]) -> dict[str, str]`:
  new id to the id it replaces, for each written decision whose id the file
  lacks and whose cause (comparison, side, label) or formula (comparison) an
  existing decision already names.
- Produces:
  `answers.written_line(decision: dict, existing: Iterable[Decision], swaps: dict[str, str]) -> str`:
  `wrote <id> (<call>)`, `re-approved <id> (<call>)` or
  `re-approved <old id> as <id> (<call>)`, plus
  `; it held the owner's answer (<answer>)` when the decision it rewrites had
  `answer:`.

Rules in `approved_decisions`, the same for a cause and a formula decision:

- An item whose cause, or whose comparison's formula difference, already has a
  decision that does not hold is re-approved: call, reason, task and
  fingerprints are rewritten. The existing formula decision is found by
  comparison; the entry's `id` is ignored unless the next rule uses it.
- The decision keeps its id, except when the new call is `domain_owner`: then it
  takes the entry's `id`, which must not be in the file (the existing "pick a
  new id" refusal).
- `answer:` says who made the call the decision holds now. A re-approval drops
  it. An entry with `"owner": true` writes `answer: <call>`, on a new decision
  too.
- `"owner"` must be a JSON boolean. `"owner": true` with `domain_owner`, or on a
  missing cut, a missing filter or a comparison decision, is an `AnswerError`
  whose message contains `owner`.
- The refusal `the owner answered ... delete it to ask again` is removed.

- [ ] **Step 1: Write the failing tests**

In `test_answers.py`:

```python
STALE_ITEM = _cause_item("k2", _cause_entry(NO_SECTION))


def test_an_answered_cause_decision_is_re_approved_in_place():
    answered = _existing(call="fix_dashboard", explanation="old", task="#12",
                         answer="fix_dashboard")  # fmt: skip

    (d,) = approved_decisions(
        [_ok("new", "k2", call="deliberate", reason="fresh")],
        {"items": [STALE_ITEM]}, CAUSE_FPS, existing=[answered],
    )  # fmt: skip

    # The analyst's call now: neither the owner's answer nor its task stays.
    assert d == {"id": "no-section", "comparison": "enrollment",
                 "cause": {"side": "cube", "label": NO_SECTION},
                 "call": "deliberate", "reason": "fresh",
                 "fingerprints": {"explanation": "p1"}}  # fmt: skip
    assert written_line(d, [answered], {}) == (
        "re-approved no-section (deliberate); it held the owner's answer (fix_dashboard)"
    )


def test_an_entry_relaying_the_owner_s_call_writes_answer():
    entry = {**_ok("new", "k2", call="deliberate", reason="fresh"), "owner": True}

    (again,) = approved_decisions(
        [entry], {"items": [STALE_ITEM]}, CAUSE_FPS,
        existing=[_existing(explanation="old")],
    )  # fmt: skip
    (first,) = approved_decisions([entry], {"items": [STALE_ITEM]}, CAUSE_FPS)

    assert again["answer"] == first["answer"] == "deliberate"
    assert list(again)[-2:] == ["answer", "fingerprints"]
    for bad in ({**entry, "call": "domain_owner"}, {**entry, "owner": "yes"},
                {"id": "t", "call": "deliberate", "reason": "r", "item": "cut:Team",
                 "owner": True}):  # fmt: skip
        with pytest.raises(AnswerError, match="owner"):
            approved_decisions([bad], {"items": [STALE_ITEM, *SORTED["items"]]},
                               {**CAUSE_FPS, **FPS})  # fmt: skip


def test_a_domain_owner_re_approval_takes_the_entry_s_id():
    stale = _existing(call="deliberate", explanation="old", answer="deliberate")

    (d,) = approved_decisions(
        [_ok("ask-again", "k2")], {"items": [STALE_ITEM]}, CAUSE_FPS, existing=[stale]
    )

    assert (d["id"], d["call"]) == ("ask-again", "domain_owner") and "answer" not in d
    assert replaced([d], [stale]) == {"ask-again": "no-section"}
    assert written_line(d, [stale], {"ask-again": "no-section"}) == (
        "re-approved no-section as ask-again (domain_owner); "
        "it held the owner's answer (deliberate)"
    )
    with pytest.raises(AnswerError, match="pick a new id"):
        approved_decisions(
            [_ok("no-section", "k2")], {"items": [STALE_ITEM]}, CAUSE_FPS,
            existing=[stale],
        )  # fmt: skip


def test_a_formula_decision_is_re_approved_under_its_own_id():
    old = Decision("f-old", "ada", "domain_owner", "which?", formula=True,
                   fingerprints={**FPS["ada"], "formula_cells": "ab" * 32,
                                 "matched_only": "2"})  # fmt: skip
    entry = {"id": "ignored", "call": "fix_dashboard", "reason": "Cube is right",
             "task": "#7", "item": "ada:formula", "owner": True}  # fmt: skip

    (d,) = approved_decisions([entry], SORTED, FPS, existing=[old], formulas=FORMULAS)
    (asked,) = approved_decisions(
        [{**FORMULA_ENTRY, "id": "f-new"}], SORTED, FPS, existing=[old],
        formulas=FORMULAS,
    )  # fmt: skip

    # The new fingerprints, and none of the old-rule keys.
    assert d == {"id": "f-old", "comparison": "ada", "formula": True,
                 "call": "fix_dashboard", "reason": "Cube is right", "task": "#7",
                 "answer": "fix_dashboard", "fingerprints": FORMULAS["ada"]}  # fmt: skip
    assert asked["id"] == "f-new" and replaced([asked], [old]) == {"f-new": "f-old"}
    assert written_line(d, [old], {}) == "re-approved f-old (fix_dashboard)"
```

`test_a_cause_already_decided_writes_nothing_more` and
`test_an_answered_cause_decision_holds_on_an_edit_that_left_its_rows_alone` stay
as they are: a decision that holds is never rewritten.

In `test_config.py`, beside
`test_write_decision_replaces_by_id_and_keeps_comments`:

```python
def test_write_decision_replaces_another_id(tmp_path):
    path = _write(tmp_path, EXAMPLE + CAUSE_DECISION)
    new = {"id": "ask-again", "comparison": "ada-y1-region",
           "cause": {"side": "cube", "label": "score has no section on the anchor date"},
           "call": "domain_owner", "reason": "asked again",
           "fingerprints": {"explanation": "0f0f"}}  # fmt: skip

    write_decision(path, new, replaces="no-section")

    ids = [d.id for d in load_view_config(path).decisions]
    assert len(ids) == 2 and "ask-again" in ids and "no-section" not in ids
    with pytest.raises(ConfigError, match="no-section"):
        write_decision(path, {**new, "id": "third"}, replaces="no-section")
```

- [ ] **Step 2: Run them to see them fail**

Run:
`uv run --with duckdb pytest tests/scripts/cube_validation/test_answers.py tests/scripts/cube_validation/test_config.py -q 2>&1 | tail -n 15`
Expected: FAIL (`replaced`, `written_line` not defined; `write_decision` takes
no `replaces`; the answered re-approval raises `AnswerError`).

- [ ] **Step 3: Implement**

- `answers.py`: the rules above, `replaced` and `written_line`. `_file_cause`
  already carries `task` and `answer`; a re-approval pops both before writing
  the entry's.
- `config.write_decision`: `replaces`, found with `_list_item` as the id is
  today. The read-back check already refuses a duplicate id.
- `cli.py`: `_write_all(writes, swaps=None)` and
  `_check_claims(writes, also=None, swaps=None)` pass
  `replaces=(swaps or {}).get(decision["id"], "")`; `_decide` computes
  `swaps = answers.replaced(decisions, cfg.decisions)` and prints
  `f"{path}: {answers.written_line(d, cfg.decisions, swaps)}"` per decision.
  `_record_answers` calls them without `swaps`.

- [ ] **Step 4: Run the whole folder**

Run:
`uv run --with duckdb pytest tests/scripts/cube_validation -q 2>&1 | tail -n 15`
Expected: PASS. A `test_cli.py` test of the removed "delete it to ask again"
refusal is deleted.

- [ ] **Step 5: Commit**

`feat(cube-validation): re-approve any re-opened decision through decide`

---

### Task 6: The `answer:` marker on a formula decision

**Files:**

- Modify: `scripts/cube_validation/config.py` (loader 801-805, the comment on
  `Decision.answer` 262-264)
- Modify: `scripts/cube_validation/answers.py` (new `answered`)
- Modify: `scripts/cube_validation/cli.py` (`_record_answers` 958-970)
- Modify: `scripts/cube_validation/report.py` (`owner_questions` 1114)
- Test: `tests/scripts/cube_validation/test_config.py`, `test_answers.py`,
  `test_report.py`

**Interfaces:**

- Produces:
  `answers.answered(decision: dict, call: str, reason: str, task: str) -> dict`:
  a copy of the file's decision with the owner's call and reason, `task` when
  not empty, and `answer: <call>` when it is a cause or formula decision.
- Produces: `owner_questions` asks no formula decision that has `answer`.

- [ ] **Step 1: Write the failing tests**

`test_config.py`, replacing `test_only_a_cause_decision_takes_an_answer`:

```python
def test_only_a_cause_or_formula_decision_takes_an_answer(tmp_path):
    group = EXAMPLE.replace('    task: ""\n', '    task: ""\n    answer: fix_cube\n')
    formula = EXAMPLE + FORMULA_DECISION.replace(
        "    call: domain_owner\n", "    call: domain_owner\n    answer: domain_owner\n"
    )

    with pytest.raises(ConfigError, match=r"answer.*cause or formula decision"):
        load_view_config(_write(tmp_path, group))
    (*_, d) = load_view_config(_write(tmp_path, formula)).decisions
    assert (d.formula, d.answer) == (True, "domain_owner")
```

`test_answers.py`:

```python
def test_an_owner_s_answer_marks_a_cause_or_formula_decision():
    formula = {"id": "f", "comparison": "ada", "formula": True, "call": "domain_owner",
               "reason": "which?", "fingerprints": FORMULAS["ada"]}  # fmt: skip
    gap = {"id": "g", "missing_cut": "Team", "call": "domain_owner", "reason": "?"}

    assert answered(formula, "fix_dashboard", "Cube is right", "#7") == {
        **formula, "call": "fix_dashboard", "reason": "Cube is right", "task": "#7",
        "answer": "fix_dashboard"}  # fmt: skip
    assert answered(gap, "deliberate", "fine", "") == {
        **gap, "call": "deliberate", "reason": "fine"}  # fmt: skip
    assert formula["call"] == "domain_owner"
```

`test_report.py`, with its `_run`, `_formula` and `_formula_diff` helpers:

```python
def test_an_answered_formula_decision_is_asked_no_more():
    asked = _formula("f1", "enrollment", "which formula?")
    done = dataclasses.replace(
        _formula("f2", "ada", "which formula?"), answer="domain_owner"
    )
    run = _run()
    run.applied.quiet_cells = [
        (asked, _formula_diff("enrollment", 12)),
        (done, _formula_diff("ada", 12)),
    ]

    (q,) = owner_questions([run])

    assert [d.id for _, d in q["decisions"]] == ["f1"]
```

- [ ] **Step 2: Run them to see them fail**

Run:
`uv run --with duckdb pytest tests/scripts/cube_validation/test_config.py tests/scripts/cube_validation/test_answers.py tests/scripts/cube_validation/test_report.py -q 2>&1 | tail -n 15`
Expected: FAIL (loader refuses `answer` on a formula decision; `answered` not
defined; the question lists `f1` and `f2`).

- [ ] **Step 3: Implement**

- Loader: `answer` is allowed when the decision has `cause` or `formula`; the
  refusal reads `belongs to a cause or formula decision`.
- `answers.answered`; `_record_answers` builds each write with it in place of
  its inline block.
- `owner_questions`: the formula loop reads the `quiet_cells` pairs whose
  decision has no `answer`.
- The comment on `Decision.answer`: who made the call the decision holds now;
  `record-answers` and a relaying `decide` entry write it; `ask-owner` asks it
  no more; no rule reads it to decide whether a decision holds.

- [ ] **Step 4: Run the whole folder**

Run:
`uv run --with duckdb pytest tests/scripts/cube_validation -q 2>&1 | tail -n 15`
Expected: PASS.

- [ ] **Step 5: Commit**

`feat(cube-validation): mark an owner's answer on a formula decision`

---

### Task 7: "To re-confirm" says why, and whose call it holds

**Files:**

- Modify: `scripts/cube_validation/report.py` (353-357)
- Modify: `scripts/cube_validation/sort.py` (`mark_decided` 770-771)
- Test: `tests/scripts/cube_validation/test_report.py`, `test_sort.py`

**Interfaces:**

- Consumes: `Applied.reconfirm_why` (Tasks 1 and 3).
- Produces: the result heading
  ``To re-confirm (approve each again through `decide`):`` and, per decision,
  `<_decision_line(d)>; re-confirm: <why>` plus
  `; holds the owner's answer (<answer>)` when it has one. A decision with no
  recorded reason (a run saved before reasons) prints `_decision_line(d)` alone.
- Produces: a stale cause decision's evidence line in `sort`,
  `decision <id>: the explanation changed since the decision; re-approve` plus
  `; it holds the owner's answer (<answer>)`.

- [ ] **Step 1: Write the failing tests**

`test_report.py`:

```python
def test_to_re_confirm_names_each_reason_and_an_owner_s_answer():
    stale = dataclasses.replace(
        _formula("f1", "enrollment", "Cube is right"),
        call="fix_dashboard", task="#7", answer="fix_dashboard",
    )  # fmt: skip
    old = _formula("f2", "ada", "which formula?")
    run = _run()
    run.applied.reconfirm = [stale, old]
    run.applied.reconfirm_why = {"f1": "Cube's formula for the measure changed"}

    text = report.render_local(run)

    assert "To re-confirm (approve each again through `decide`):" in text
    assert (
        "`f1` (enrollment formula, fix_dashboard): Cube is right; re-confirm: "
        "Cube's formula for the measure changed; holds the owner's answer "
        "(fix_dashboard)"
    ) in text
    assert "`f2` (ada formula, domain_owner): which formula?\n" in text
    assert "the SQL changed, or a formula difference's cells did" not in text
```

`test_sort.py`:

```python
def test_a_stale_cause_decision_s_line_names_the_owner_s_answer(tmp_path):
    run = _fp_run(_groups("Newark"))
    (key,) = open_items(run)
    item = _item(key, _explanation_file(tmp_path), ("cube", NO_SECTION, 30))
    d = _cause_decision("a", NO_SECTION, call="fix_dashboard", explanation="old",
                        task="#7", answer="fix_dashboard")  # fmt: skip

    mark_decided(run, [item], [d], note=True)

    assert item["decided"] is False
    assert item["evidence"][0] == (
        "decision a: the explanation changed since the decision; re-approve; "
        "it holds the owner's answer (fix_dashboard)"
    )
```

- [ ] **Step 2: Run them to see them fail**

Run:
`uv run --with duckdb pytest tests/scripts/cube_validation/test_report.py tests/scripts/cube_validation/test_sort.py -q 2>&1 | tail -n 15`
Expected: FAIL on the heading and both lines.

- [ ] **Step 3: Implement** the 2 line formats above.

- [ ] **Step 4: Run the whole folder**

Run:
`uv run --with duckdb pytest tests/scripts/cube_validation -q 2>&1 | tail -n 15`
Expected: PASS after updating tests that quote the old heading.

- [ ] **Step 5: Commit**

`feat(cube-validation): say why a decision reads re-confirm`

---

### Task 8: `sort` lists a cause decision no row carries

**Files:**

- Modify: `scripts/cube_validation/sort.py` (new `no_row_causes`,
  `no_row_lines`; `sort_run` 1734-1825)
- Test: `tests/scripts/cube_validation/test_sort.py`

**Interfaces:**

- Produces:
  `sort.no_row_causes(recorded: list[Decision], items: list[dict], closed: list[dict], raw: list, current: set[str], *, complete: bool) -> list[Decision]`.
  `raw` is `explain.run_stored`'s runs over `with_closed(run)` (before
  `closed_groups` splits them); `current` is the comparison ids this run
  composed and `sort` did not find stale; `complete` is true when the
  explanations ran and the sort was not narrowed by `--comparison`.
- Produces: `sort.no_row_lines(found: list[Decision]) -> list[str]`, empty when
  `found` is.
- Produces: `sort.json` key `no_rows`, the listed decision ids.

A cause decision is listed only when all of these hold: `complete`; it has
`fingerprints.explanation`; its comparison is in `current`; no `Ran` in `raw`
over that comparison has `found is None`; and its `(side, label)`, digits masked
as `mask_digits` does, is on no item's and no `closed` entry's `cause` list for
that comparison, and has no row in any `Ran` outcome (`outcome.counts[bucket]`
with `explanation.causes[bucket]`).

Lines:

```text
No longer needed (no rows carry this cause):
- ddi-090 (enrollment, cube cause `score has no section`, fix_cube)
    task #6401; if the fix shipped, delete this decision
- ddi-142 (enrollment, dashboard cause `score dated after the week`, deliberate)
```

The task line prints for a `fix_` call only. The block goes to the terminal
after `batch_lines`; nothing is posted, and no command deletes a decision.

- [ ] **Step 1: Write the failing test**

```python
def _no_rows(recorded, run, *, raw=None, closed=(), current=("enrollment",),
             complete=True, items=()):  # fmt: skip
    from cube_validation.sort import no_row_causes

    return no_row_causes(recorded, list(items), list(closed),
                         raw if raw is not None else [_ran_over(run)[1]],
                         set(current), complete=complete)  # fmt: skip


def test_a_cause_no_row_carries_is_listed_only_when_the_sort_can_know(tmp_path):
    from cube_validation.sort import no_row_lines

    run = _fp_run(_groups("Newark"))
    carried = _cause_decision("a", NO_SECTION, explanation="p1")
    gone = _cause_decision("b", LATE, side="dashboard", call="fix_cube",
                           explanation="p1", task="#6401")  # fmt: skip
    bare = _cause_decision("c", "never explained")
    recorded = [carried, gone, bare]
    _, failed = _ran_over(run)
    failed = dataclasses.replace(failed, found=None, why="saved rows gone")
    closed = [{"comparison": "enrollment", "closed": True,
               "cause": [{"side": "dashboard", "label": LATE, "n_rows": 5}]}]  # fmt: skip

    assert _no_rows(recorded, run) == [gone]
    assert _no_rows(recorded, run, complete=False) == []
    assert _no_rows(recorded, run, current=()) == []
    assert _no_rows(recorded, run, raw=[failed]) == []
    assert _no_rows(recorded, run, closed=closed) == []
    assert no_row_lines([gone]) == [
        "No longer needed (no rows carry this cause):",
        f"- b (enrollment, dashboard cause `{LATE}`, fix_cube)",
        "    task #6401; if the fix shipped, delete this decision",
    ]
    assert no_row_lines([]) == []
```

Add `import dataclasses` to the module if it lacks it.

- [ ] **Step 2: Run it to see it fail**

Run:
`uv run --with duckdb pytest tests/scripts/cube_validation/test_sort.py -q 2>&1 | tail -n 15`
Expected: FAIL (`no_row_causes` not defined).

- [ ] **Step 3: Implement**

The 2 functions, then `sort_run`: keep the raw runs in a name before
`closed_groups`; `current = set(run.moments) - set(stale)`;
`complete = explanations is not None and wanted is None`; add `"no_rows"` to the
`sort.json` payload and print `no_row_lines` after `batch_lines`.

- [ ] **Step 4: Run the whole folder**

Run:
`uv run --with duckdb pytest tests/scripts/cube_validation -q 2>&1 | tail -n 15`
Expected: PASS.

- [ ] **Step 5: Commit**

`feat(cube-validation): list a cause decision no row carries`

---

### Task 9: `sort` shows the counts that moved

**Files:**

- Modify: `scripts/cube_validation/sort.py` (new `cause_counts`,
  `formula_counts`, `previous_counts`, `count_lines`; `sort_run` 1785-1825)
- Test: `tests/scripts/cube_validation/test_sort.py`

**Interfaces:**

- Consumes: `decisions.kind_counts` (Task 3).
- Produces: `sort.cause_counts(items: list[dict]) -> dict[str, int]`: per
  decision id, the `n_rows` of every cause entry whose `item["decisions"]` mark
  is that id (the sum `cause_asks` posts as a bound).
- Produces: `sort.formula_counts(run: RunResult) -> dict[str, dict[str, int]]`:
  per comparison with a holding formula decision (`run.applied.quiet_cells`),
  `decisions.kind_counts` of its difference.
- Produces: `sort.previous_counts(run_json: Path, fact: str) -> dict`: the
  `counts` of the `sort.json` beside `run_json`; when there is none, of the
  `sort.json` in the newest earlier run folder of the same file (a sibling of
  `run_json.parent` whose name sorts before it) whose `run.json` records `fact`;
  else `{}`. An unreadable file, or one with no `counts`, reads as `{}` and ends
  the search.
- Produces:
  `sort.count_lines(now: dict, before: dict, recorded: list[Decision], wanted: set[str] | None = None) -> list[str]`.
- Produces: `sort.json` key `counts`, `{"causes": {...}, "formulas": {...}}`.

`count_lines` is empty when `before` is empty or nothing moved. With `wanted`,
only those comparisons' decisions print. An id the file no longer holds is
skipped. Format:

```text
Counts moved since the last sort:
- a (enrollment, cube cause `score has no section`): 1,204 rows, was 1,180
- b (enrollment, dashboard cause `score dated after the week`): no rows, was 40
- c (enrollment, cube cause `new words`): 12 rows, new
- f1 (enrollment formula): all_rows_matched 6 cells, was 4; not_all_rows_matched 2 cells, new
```

A formula line names only the kinds that moved. `sort_run` reads
`previous_counts` before it writes `sort.json`.

- [ ] **Step 1: Write the failing tests**

```python
def test_count_lines_print_only_what_moved():
    from cube_validation.sort import count_lines

    a = _cause_decision("a", NO_SECTION, explanation="p1")
    b = _cause_decision("b", LATE, side="dashboard", explanation="p1")
    f = Decision("f1", "enrollment", "domain_owner", "which?", formula=True)
    before = {"causes": {"a": 1180, "b": 40, "same": 7},
              "formulas": {"enrollment": {"all_rows_matched": 4}}}  # fmt: skip
    now = {"causes": {"a": 1204, "same": 7},
           "formulas": {"enrollment": {"all_rows_matched": 6,
                                       "not_all_rows_matched": 2}}}  # fmt: skip

    assert count_lines(now, before, [a, b, f]) == [
        "Counts moved since the last sort:",
        f"- a (enrollment, cube cause `{NO_SECTION}`): 1,204 rows, was 1,180",
        f"- b (enrollment, dashboard cause `{LATE}`): no rows, was 40",
        "- f1 (enrollment formula): all_rows_matched 6 cells, was 4; "
        "not_all_rows_matched 2 cells, new",
    ]
    assert count_lines(now, now, [a, b, f]) == []
    # A sort saved before counts: nothing to compare with.
    assert count_lines(now, {}, [a, b, f]) == []
    assert count_lines(now, before, [a, b, f], wanted={"ada"}) == []


def test_previous_counts_come_from_the_replaced_sort_then_an_earlier_folder(tmp_path):
    from cube_validation.sort import previous_counts

    def folder(name, fact, counts=None, sort=True):
        d = tmp_path / "v" / name
        d.mkdir(parents=True)
        (d / "run.json").write_text(json.dumps({"fact": fact}))
        if sort:
            payload = {"items": []} if counts is None else {"counts": counts}
            (d / "sort.json").write_text(json.dumps(payload))
        return d / "run.json"

    folder("2026-10-01", "d.t", {"causes": {"a": 1}})
    folder("2026-10-02", "d.other", {"causes": {"a": 2}})
    new = folder("2026-10-03", "d.t", sort=False)
    replaced = folder("2026-10-04", "d.t", {"causes": {"a": 4}})
    old_shape = folder("2026-10-05", "d.t")

    assert previous_counts(new, "d.t") == {"causes": {"a": 1}}
    assert previous_counts(replaced, "d.t") == {"causes": {"a": 4}}
    assert previous_counts(old_shape, "d.t") == {}
    assert previous_counts(new, "d.none") == {}


def test_cause_counts_sum_each_decision_s_rows_across_items(tmp_path):
    from cube_validation.sort import cause_counts

    run = _fp_run(_groups("Newark", "Miami"))
    explanation = _explanation_file(tmp_path)
    items = [_item(k, explanation, ("cube", NO_SECTION, 20), ("dashboard", LATE, 10))
             for k in open_items(run)]  # fmt: skip
    a = _cause_decision("a", NO_SECTION, explanation=explanation["fingerprint"])
    mark_decided(run, items, [a])

    assert cause_counts(items) == {"a": 40}
```

- [ ] **Step 2: Run them to see them fail**

Run:
`uv run --with duckdb pytest tests/scripts/cube_validation/test_sort.py -q 2>&1 | tail -n 15`
Expected: FAIL (names not defined).

- [ ] **Step 3: Implement**

The 4 functions, then `sort_run`: `before = previous_counts(run_json, cfg.fact)`
ahead of `checkpoints.write_text`; add `"counts"` to the payload; print
`count_lines(counts, before, cfg.decisions, wanted)` after the "No longer
needed" block.

- [ ] **Step 4: Run the whole folder**

Run:
`uv run --with duckdb pytest tests/scripts/cube_validation -q 2>&1 | tail -n 15`
Expected: PASS.

- [ ] **Step 5: Commit**

`feat(cube-validation): show which decided counts moved since the last sort`

---

### Task 10: Rule text, the load test and the end checks

**Files:**

- Modify: `.claude/skills/cube-validation/SKILL.md` (open it with the Read tool;
  steps 5, 6 and 7)
- Modify: `docs/guides/cube-validation.md` ("A formula difference" 255-266,
  "Decisions" 312-315)
- Test: `tests/scripts/cube_validation/test_config.py`

**Interfaces:**

- Consumes: every earlier task.

- [ ] **Step 1: Write the load test**

```python
VALIDATION_FILES = sorted(
    (Path(__file__).resolve().parents[3] / "src" / "cube" / "validation").glob("*.yml")
)


@pytest.mark.parametrize("path", VALIDATION_FILES, ids=lambda p: p.name)
def test_every_committed_validation_file_loads(path):
    assert load_view_config(path).comparisons


def test_there_is_a_committed_validation_file_to_load():
    assert VALIDATION_FILES
```

Run:
`uv run --with duckdb pytest tests/scripts/cube_validation/test_config.py -q 2>&1 | tail -n 15`
Expected: PASS at once (it guards the constraint; no code step follows it).

- [ ] **Step 2: Rewrite the rule text**

State each rule below where the file states the old one. Change no other
sentence. Then search for stragglers:
`grep -rn "formula_cells\|delete it to ask again\|never re-approved\|whose SQL changed" .claude/ docs/guides/`
(the `compare` staleness lines in step 5 that say "Cube's SQL changed" are a
different rule and stay).

- `SKILL.md` step 5: an unrelated upstream view edit sends only a `group` or
  comparison (`all_groups`) decision to re-confirm.
- `SKILL.md` step 6: `sort` also prints "No longer needed (no rows carry this
  cause)" for a cause decision whose cause no row carries, only after a full
  sort on a current result; for a `fix_` call it names the task and says to
  delete the decision if the fix shipped; the tool deletes nothing. It also
  prints "Counts moved since the last sort", local only.
- `SKILL.md` step 7, `approved.json`: an entry may carry `"owner": true` when
  the call is the owner's, relayed by the analyst; `decide` then writes
  `answer:`.
- `SKILL.md` step 7, `decide`: a formula item's decision records
  `fingerprints.kinds`, `measure`, `sheet` and `definitions`; a cause decision
  records `fingerprints.explanation` only.
- `SKILL.md` step 7, formula decisions: one holds while the difference is of a
  kind it covered (`all_rows_matched`: every row in the cell matched and the
  numbers differ; `not_all_rows_matched`: the cell holds unmatched rows and
  still differs on the matched ones), Cube's measure and the sheet's formula are
  unchanged, and the `definitions:` it recorded are unchanged. More or fewer
  cells of a covered kind re-open nothing. One written before `kinds` holds
  while both SQL fingerprints hold and the difference stays within the kinds it
  had. Keep "read a formula decision's state only after a full `sort`". Never
  edit `kinds` by hand.
- `SKILL.md` step 7, cause decisions: one holds while its explanation still
  gives its cause the same rows; changed SQL alone re-opens nothing.
- `SKILL.md` step 7, re-confirm, one rule for both: approve the item again in
  `approved.json` and run `decide`, which rewrites the call, reason, task and
  fingerprints under the decision's own id. A `domain_owner` re-approval takes
  the entry's new id, so the owner's session asks it. Nothing is deleted by
  hand. `answer:` says who made the call the decision holds now; a re-approval
  drops it unless the entry says `"owner": true`. The result's "To re-confirm"
  line gives the reason and names an owner's answer.
- `SKILL.md` step 7, deleting a stored explanation: its decisions re-open and
  the analyst approves them again.
- `docs/guides/cube-validation.md`, "A formula difference": the 2 kinds in the
  plain words above, and that a decision on one covers that kind.
- `docs/guides/cube-validation.md`, "Decisions", last paragraph: when a decision
  holds (cause: its explanation; formula: kind and both formulas; a group or
  whole-comparison decision: the SQL on both sides), and that a re-opened
  decision is approved again through `decide`, whoever made the call.

- [ ] **Step 3: Lint what the commit hook does not**

Run from the worktree root:
`/workspaces/teamster/.trunk/tools/trunk check --force --no-fix .claude/skills/cube-validation/SKILL.md docs/guides/cube-validation.md scripts/cube_validation/*.py tests/scripts/cube_validation/test_decisions.py tests/scripts/cube_validation/test_answers.py tests/scripts/cube_validation/test_sort.py tests/scripts/cube_validation/test_config.py tests/scripts/cube_validation/test_report.py tests/scripts/cube_validation/test_pipeline_slices.py </dev/null 2>&1 | tail -n 30`
Expected: `No issues`. Fix findings; formatting is the hook's.

- [ ] **Step 4: Run the whole folder**

Run:
`uv run --with duckdb pytest tests/scripts/cube_validation -q 2>&1 | tail -n 15`
Expected: PASS, 0 failed.

- [ ] **Step 5: Check the saved DDI run, read-only**

This reads the committed file and the cached run and writes nothing. If
`~/.cache/cube-validation/ddi_suite/` holds no run, say so and skip to Step 7.

```bash
uv run python - <<'EOF' 2>&1 | tail -n 12
import importlib.util, sys
from pathlib import Path

pkg = "scripts/cube_validation"
spec = importlib.util.spec_from_file_location(
    "cube_validation", f"{pkg}/__init__.py", submodule_search_locations=[pkg]
)
module = importlib.util.module_from_spec(spec)
sys.modules["cube_validation"] = module
spec.loader.exec_module(module)
from cube_validation import config, results

cfg = config.load_view_config(Path("src/cube/validation/ddi_suite.yml"))
saved, _ = results._reapplicable(cfg, Path.home() / ".cache" / "cube-validation")
applied = results._apply_saved(cfg, saved)
print(len(applied.reconfirm), "to re-confirm")
for i, why in sorted(applied.reconfirm_why.items()):
    print(i, "-", why)
print(len(applied.causes), "cause decisions standing")
EOF
```

Expected on the run of 2026-12-10: `5 to re-confirm` (26 before this change),
all 5 with `its comparison is not in the run; compare it` — the 2 formula
decisions on the comparisons that could not be compared and the 3
whole-comparison decisions on unconfirmed comparisons — and
`61 cause decisions standing` (every cause decision in the file). Report the
numbers you get; a different count is a finding, not a number to adjust.

- [ ] **Step 6: Check the decisions from before the `scope` edit, read-only**

The spec's second check: decisions written before commit `ca637eda4b` changed
the comparisons' SQL, applied to the run made after it.

```bash
mkdir -p "<your session scratchpad>/before-scope"
git show "ca637eda4b^:src/cube/validation/ddi_suite.yml" \
  > "<your session scratchpad>/before-scope/ddi_suite.yml"
```

Load that copy in place of the committed file in Step 5's script (the file name
keeps the cache key `ddi_suite`). Expected: no cause decision is in
`applied.reconfirm`. Then read the `sort.json` beside the cached `run.json` and
call
`sort.mark_decided(dataclasses.replace(saved, applied=applied), items, cfg.decisions)`
on a deep copy of its `items`: report how many decidable items read `decided`,
and for each that does not, whether its line says the explanation changed. An
item undecided for any other reason is a finding.

- [ ] **Step 7: Check the 2 Literacy files load**

```bash
for f in student_assessment_expectations_view student_assessment_goals_view; do
  git show "origin/cristinabaldor/test/claude-lit-dashboard-validation:src/cube/validation/${f}.yml" \
    > "<your session scratchpad>/${f}.yml"
done
```

Load each with `config.load_view_config` (the loader of Step 5) and print its
decision count. Expected: both load. A refusal is a finding: the loader must
accept it, the file is not edited.

- [ ] **Step 8: Commit, push, and report**

`docs(cube-validation): state the hold and re-confirm rules as built`

Push the branch. Report: the suite's pass count, the numbers from Steps 5 and 6,
and Step 7's result. The live acceptance run (`compare --all --local-main`, then
`sort --local-main`, on the DDI file, re-confirm count unchanged afterwards)
bills BigQuery and needs the analyst's runner in the main checkout: name it as
the user's next step, do not start it.
