# Cube build tracking (2 issues + Asana approvals) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Owner questions post as a comment on the validate issue with 1 Asana
approval subtask each, `record-answers` records only approved answers with their
approval link, and the 3 Cube skills and 2 guides describe the 2-issue tracking
model.

**Architecture:** Code changes stay inside `scripts/cube_validation/`
(`answers.py`, `report.py`, `review.py`, `cli.py`, `config.py`) plus a test in
`tests/scripts/test_asana_sync.py`. Skills and guides are rewritten after the
code, in separate commits.

**Tech Stack:** Python 3.14 (`except A, B:` syntax is valid here), pytest,
Markdown skills.

**Spec:** `docs/superpowers/specs/2026-12-11-cube-build-tracking-design.md`

**Worktree:**
`/workspaces/teamster/.claude/worktrees/cristinabaldor/feat/claude-cube-validation-validate-command`
(branch `cristinabaldor/feat/claude-cube-validation-validate-command`, PR
#6744). Run every command from it with `git -C <worktree>` or `cd <worktree>`
and `uv run`. IDE Pyright errors on worktree files are false positives.

## Global Constraints

- Code/test commits and skill/doc commits are separate; each task below is one
  commit of one kind.
- Commit messages: conventional commits, ending with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Stage named files
  only, never `-A`.
- Suite: `uv run --with duckdb pytest tests/scripts/cube_validation -q`; plus
  `uv run pytest tests/scripts/test_asana_sync.py -q` for Task 5. Never bare
  `uv run pytest`.
- Lint markdown before committing a doc task:
  `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <files> </dev/null`
  from inside the worktree; fix lint findings, leave formatting to the commit
  hook.
- Open any file under `.claude/` or `docs/` with the Read tool, never `cat`.
- Do not push, post to GitHub, or write to Asana.
- Text that reaches GitHub or a commit carries no student or staff name, number
  or row (the existing masking stays as is).
- Fixed labels, verbatim: `(deliberate)`, `(fix the dashboard)`, `(fix Cube)`,
  `(fix the source)`, mapping to `deliberate`, `fix_dashboard`, `fix_cube`,
  `fix_source`.
- Line 2 format, verbatim:
  `Q<n> · <decision ids, ", "-joined> · <validation file paths, ", "-joined>`
  (separator is space, middle dot U+00B7, space).
- Recorded reason suffix, verbatim: ` Owner: <note> (approved: <link>)`.
- Comment marker, verbatim: `## <domain> owner review <YYYY-MM-DD>`.

## Review Focus

- An answers file with an approval link that is a GitHub URL or `#123`: refused,
  naming `approval` (Task 1).
- Recording the same answers file twice: the second run reports "already
  recorded" and writes nothing (Task 1).
- A question whose decisions span 2 validation files: line 2 lists both paths,
  each once, in decision order (Task 3).
- `ask-owner` with no owner questions: no drafts file is written and stderr
  names none (Task 3).
- An approval subtask under a decisions task under the build task: not a row,
  not reported as an untagged task, by `asana_sync.py` (Task 5).

---

### Task 1: `record-answers` records approved answers only

**Files:**

- Modify: `scripts/cube_validation/config.py` (beside `TASK_REF`, `CALLS`)
- Modify: `scripts/cube_validation/answers.py:808-1006` (`AnswerError`,
  `Answer`, `parse_answers`, `answer_changes`)
- Modify: `scripts/cube_validation/cli.py:506-516` (parser), `:896-899`
  (dispatch), `:1189-1251` (`_record_answers`)
- Test: `tests/scripts/cube_validation/test_answers.py:600-700`,
  `tests/scripts/cube_validation/test_cli.py:6810-7130`

**Interfaces:**

- Produces: `config.APPROVAL_REF = re.compile(r"https://app\.asana\.com/\S+")`;
  `config.ANSWER_CALLS = ("deliberate", "fix_dashboard", "fix_cube", "fix_source")`;
  `config.CALL_LABELS: dict[str, str]` =
  `{"deliberate": "deliberate", "fix_dashboard": "fix the dashboard", "fix_cube": "fix Cube", "fix_source": "fix the source"}`
  (Task 3 uses it); `answers.Answer` gains a last field `approval: str = ""`
  (after `task`); CLI `record-answers <files> --answers <file> [--yes]`.

- [ ] **Step 1: Write the failing tests** in `test_answers.py`:
  - Update `test_parse_answers_reads_the_one_json_block`: each entry gains
    `"approval": "https://app.asana.com/0/1/11"` (and `/12`); expected
    `Answer(..., approval="https://app.asana.com/0/1/11")`.
  - Add to `test_parse_answers_refuses`'s parameters (each entry otherwise
    valid, with `note` and `approval`):
    - no `approval` key → match `"approval"`;
    - `"approval": "#6716"` → match `"app.asana.com"`;
    - `"approval": "https://github.com/x/y/issues/1"` → match `"app.asana.com"`;
    - `"call": "domain_owner"` → match `"domain_owner"`;
    - `"note": ""` → match `"note"`.
  - Give every other existing valid entry in the parametrized refusals an
    `approval` and a non-empty `note`, so each still fails for its own reason.

- [ ] **Step 2: Write the failing tests** in `test_cli.py`:
  - `_answer(decisions, call, note="n", task="", approval="https://app.asana.com/0/1/2")`
    adds `approval`; `_record` passes
    `["record-answers", *paths, "--answers", str(comment), *extra]` (no
    `--author`).
  - Rename
    `test_record_answers_dry_run_prints_author_and_changes_writes_nothing` to
    `test_record_answers_dry_run_prints_the_file_and_changes_writes_nothing`;
    assert `out.startswith("Answers from comment.md\n")` and
    `"Owner: the fact drops them (approved: https://app.asana.com/0/1/2)" in out`.
  - `test_record_answers_maps_calls_to_tasks_block`: drop the `paterson-scope`
    `domain_owner` answer and its asserts; `no-team` gets note
    `"no team in Cube"`; expected reasons end with
    `" Owner: <note> (approved: https://app.asana.com/0/1/2)"`; `no-team` keeps
    task `"#7"`.
  - `test_record_answers_twice_adds_the_note_once`: second run prints
    `already recorded` and the reason ends with the suffix once.
  - Add `test_record_answers_refuses_the_author_flag`: passing `--author x`
    exits non-zero (argparse `SystemExit`).
  - Update every other `test_record_answers_*` and `test_answers.py` test that
    builds answers to carry `approval` and a note.

- [ ] **Step 3: Run the tests to verify they fail**

  Run:
  `uv run --with duckdb pytest tests/scripts/cube_validation/test_answers.py tests/scripts/cube_validation/test_cli.py -q -k "answer or record"`
  Expected: FAIL (unknown `approval`, `--answers` not recognized).

- [ ] **Step 4: Implement**
  - `parse_answers`: require `approval` matching `APPROVAL_REF.fullmatch`
    (error:
    `"{where}: approval must be an https://app.asana.com/ link to the approved subtask; got {value!r}"`);
    require non-empty `note`; accept `call` only from `ANSWER_CALLS`
    (`domain_owner` gets its own message: an approved subtask always proposes 1
    of the 4 labelled calls). `fix_source` task rule unchanged.
  - `answer_changes`: suffix `f" Owner: {a.note} (approved: {a.approval})"`,
    appended unless the reason already ends with it. Drop the
    `domain_owner`-needs-a-note branch (unreachable now).
  - CLI: `--answers` (`type=Path`, required, help "the approved answers, 1
    fenced json block"); remove `--author`;
    `_record_answers(views, answers, yes, *, known)` prints
    `f"Answers from {answers.name}"` first; missing file refusal
    `f"{answers}: no such answers file"`.
  - Update the docstrings of `Answer`, `parse_answers`, `answer_changes`,
    `_record_answers` and `AnswerError` to the approved-subtask input.

- [ ] **Step 5: Run the suite**

  Run: `uv run --with duckdb pytest tests/scripts/cube_validation -q` Expected:
  PASS.

- [ ] **Step 6: Commit**
      `feat(cube-validation): record-answers takes approved Asana subtasks`

### Task 2: `ask-owner` renders a comment on the validate issue

**Files:**

- Modify: `scripts/cube_validation/report.py:1508-1884` (`render_review_issue` →
  `render_owner_comment`, `_review_body`), `:455-470` (local result's "Fill in
  `task`" line)
- Modify: `scripts/cube_validation/review.py:18-198` (`ask_owner`)
- Modify: `scripts/cube_validation/cli.py:518-520`, `:862-893`
- Test: `tests/scripts/cube_validation/test_report.py` (every
  `render_review_issue` use), `test_cli.py:4805` and other ask-owner tests

**Interfaces:**

- Consumes: nothing from Task 1.
- Produces:
  `report.render_owner_comment(domain, runs, definitions=None, questions=None, causes=None, comments=None, decided=None, json_link=None, still=None, unpublished=None, still_link=None, notes=None, day: str = "") -> str`
  (same arguments as today plus `day`); `review.ask_owner(...)` passes
  `day=now.date().isoformat()`.

- [ ] **Step 1: Rename in tests.** Replace `render_review_issue` with
      `render_owner_comment` throughout `test_report.py` (and any other test
      importing it).

- [ ] **Step 2: Write the failing tests** in `test_report.py`:
  - Replace `test_review_issue_structure_and_redaction` with
    `test_owner_comment_structure_and_redaction`:
    `body = render_owner_comment("Registrar", [_run()], day="2026-12-11")`;
    `body.startswith("## Registrar owner review 2026-12-11\n")`;
    `"## What and why" not in body and "## Proposed approach" not in body`;
    `"approval subtask in Asana" in body`; the closing ask comes before
    `"<details>\n<summary>For Claude</summary>"`; ends with `</details>`; the
    existing redaction asserts stay.
  - `test_owner_comment_without_a_day_has_a_bare_marker`: no `day` →
    `body.startswith("## Registrar owner review\n")`.
  - `test_still_and_notes_are_subsections_of_the_comment`: with `still` and
    `notes` given, `"\n### Still with the analyst\n" in body` and
    `"\n### Notes\n" in body`, and no line equals `"## Still with the analyst"`.
  - The local result test at `test_report.py:470`: expect
    ``"Fill in `task` with each question's approval subtask link once the subtasks exist: `owner-1`"``.

- [ ] **Step 3: Write the failing test** in `test_cli.py`: in
      `test_ask_owner_says_which_tasks_to_fill_in`, assert
      `"approval subtask" in captured.err` beside the existing asserts.

- [ ] **Step 4: Run to verify they fail**

  Run:
  `uv run --with duckdb pytest tests/scripts/cube_validation/test_report.py tests/scripts/cube_validation/test_cli.py -q -k "owner or review or fill"`
  Expected: FAIL.

- [ ] **Step 5: Implement**
  - Rename the function; `_review_body` takes `day`, opens with the marker,
    keeps the intro sentences and the question bullets, demotes "Still with the
    analyst" and "Notes" headings to `###`, drops the `## What and why` and
    `## Proposed approach` headings. Closing ask, exact copy: "Each question has
    an approval subtask in Asana assigned to you. Approve it, or request changes
    with a note saying what you want instead. An approved answer is recorded as
    a decision, so later runs stay quiet on it." The "For Claude" fold and the
    questions-JSON line stay after it.
  - `ask_owner`'s stderr reminder:
    `"Once the approval subtasks exist, set `task` to each question's subtask link on: " + ", ".join(waiting)`.
  - CLI help: `"print the owner-review comment for the validate issue"`; the
    follow-up note:
    `"After posting the comment, post these as follow-up comments on the validate issue, in order: "`.
  - `BODY_WARN_CHARS` and the follow-up-comment split are unchanged; any message
    that says "issue body" now says "comment".

- [ ] **Step 6: Run the suite** (command as Task 1 Step 5). Expected: PASS.

- [ ] **Step 7: Commit**
      `feat(cube-validation): ask-owner renders the owner-review comment`

### Task 3: `ask-owner` writes 1 subtask draft per question

**Files:**

- Modify: `scripts/cube_validation/report.py` (new `subtask_draft`)
- Modify: `scripts/cube_validation/review.py` (`ask_owner` gains `drafts`)
- Modify: `scripts/cube_validation/cli.py` (`ask-owner` dispatch writes the
  file)
- Test: `test_report.py`, `test_cli.py`

**Interfaces:**

- Consumes: `config.CALL_LABELS` (Task 1); `render_owner_comment` (Task 2).
- Produces: `report.subtask_draft(question: dict, files: dict[str, str]) -> str`
  where `question` is one `answers.questions_json` entry (`id`, `decisions`) and
  `files` maps decision id → repo-relative validation file path;
  `review.ask_owner(..., drafts: list[str] | None = None)` appends 1 draft per
  question in question order.

- [ ] **Step 1: Write the failing tests** in `test_report.py`:
  - `test_subtask_draft_fills_line_2`: question
    `{"id": "Q2", "decisions": ["a", "b"]}`, files
    `{"a": "src/cube/validation/x.yml", "b": "src/cube/validation/x.yml"}` → the
    draft contains the line `"Q2 · a, b · src/cube/validation/x.yml"` exactly
    once, a title line ending
    `"(deliberate | fix the dashboard | fix Cube | fix the source)"`, and
    placeholder lines for the reason, the comment link and the fix-source task
    link (the last saying it is kept only with `(fix the source)`).
  - `test_subtask_draft_lists_each_file_once_in_decision_order`: decisions
    `["a", "b", "c"]` in files `x.yml`, `y.yml`, `x.yml` → line 2 ends
    `" · x.yml, y.yml"`.

- [ ] **Step 2: Write the failing tests** in `test_cli.py`:
  - `test_ask_owner_writes_a_subtask_draft_per_question` (reuse the setup of
    `test_ask_owner_says_which_tasks_to_fill_in`): after `ask-owner`, the file
    `<cache_root>/<key>/owner-subtasks.md` exists, holds `"Q1 · team-cut · "`,
    and stderr names its path.
  - `test_ask_owner_writes_no_drafts_without_questions`: a file with no
    `domain_owner` decision → no `owner-subtasks.md`, and stderr does not
    mention it.

- [ ] **Step 3: Run to verify they fail** (`-k "draft"`). Expected: FAIL.

- [ ] **Step 4: Implement**
  - `subtask_draft` returns Markdown for one question: `## Q<n>`, a `Title:`
    line
    `<proposed answer> (<labels " | "-joined, from CALL_LABELS in ANSWER_CALLS order>)`,
    then `Description:` and the 4 lines of the spec's format (line 1, 3 and 4 as
    `<...>` placeholders; line 2 filled).
  - `ask_owner` builds `files` as
    `{d.id: explanation_source(f).view_file for cfg, f in zip(configs, view_files) for d in cfg.decisions}`
    (reuse the `sources` it already computes) and appends
    `subtask_draft(q, files)` per entry of `questions` when `drafts` is given.
  - CLI: when `drafts` is non-empty, write them `"\n".join`-ed to
    `cache_root() / configs[0].key / "owner-subtasks.md"` and print to stderr
    `f"Approval subtask drafts, 1 per question: {path}"`.

- [ ] **Step 5: Run the suite.** Expected: PASS.

- [ ] **Step 6: Commit**
      `feat(cube-validation): ask-owner drafts an approval subtask per question`

### Task 4: Task links and the "review issue" wording sweep

**Files:**

- Modify: `scripts/cube_validation/config.py:26-32` (comments), `:690-700`
  (`_task_ref` docstring), `:385-390`
- Modify: comments and docstrings in `decisions.py:131`, `sort.py`,
  `compare.py`, `review.py`, `answers.py`, `report.py`, `describe.py`, `cli.py`
- Test: `tests/scripts/cube_validation/test_config.py:798`

- [ ] **Step 1: Write the test.** Rename
      `test_domain_owner_task_can_wait_for_the_review_issue` to
      `test_domain_owner_task_can_wait_for_its_approval_subtask` (body
      unchanged). Add `test_a_domain_owner_task_may_be_an_asana_subtask_link`:
      `EXAMPLE` with `call: domain_owner` and
      `task: https://app.asana.com/0/1213735218595734/1214000000000001` loads,
      and `.decisions[0].task` equals that link.

- [ ] **Step 2: Run it.** `-k "task"` on `test_config.py`. Expected: PASS (no
      code change needed; if it fails, stop and report).

- [ ] **Step 3: Sweep.** Every comment or docstring that says the owner review
      issue, the review issue, or "after the issue posts" now names the
      owner-review comment on the validate issue, or the approval subtask where
      it means a decision's `task`. Follow `.claude/rules/comments.md`: keep the
      constraint, cut history.

- [ ] **Step 4: Verify.**
      `rg -n -i "review issue|owner review issue" scripts/cube_validation`
      returns nothing; the suite passes.

- [ ] **Step 5: Commit**
      `refactor(cube-validation): name the owner-review comment and approval subtasks`

### Task 5: `asana_sync.py` reads the new layout

**Files:**

- Modify: `scripts/asana_sync.py` (module docstring lines 15-50,
  `is_work_item`/`rows_under` docstrings, the "Not live yet under a work issue"
  report line near `:1019`)
- Test: `tests/scripts/test_asana_sync.py`

- [ ] **Step 1: Write the tests** beside
      `test_row_under_a_work_issue_under_the_hub_takes_the_issue_status`:
  - `test_row_under_a_pr_task_under_the_build_task_takes_the_pr_status`: build
    `"#6461 | feat(cube): build Literacy Dashboard in Cube"`, PR
    `"#7101 | feat(dbt): add tier to fct_x"`, row tagged `measure` under the PR
    → `rows == [(row, pr)]` and `want_status_pr(...) == "needs-data"`.
  - `test_approval_subtasks_under_the_decisions_task_are_not_rows`: build →
    `"Decisions: Literacy Dashboard"` → 2 untagged tasks named
    `"Half-days count as absences (fix the dashboard)"` and
    `"Tier comes from the latest benchmark (deliberate)"` → `rows_under` returns
    `([], [])`.
  - If the existing owner-review test
    (`test_validate_task_is_not_a_work_item_but_an_owner_review_is`) stays true,
    keep it (legacy tasks still exist).

- [ ] **Step 2: Run** `uv run pytest tests/scripts/test_asana_sync.py -q`.
      Expected: PASS with no logic change. If either new test fails, fix the
      smallest rule in `is_work_item`/`rows_under` and say so in the commit
      body.

- [ ] **Step 3: Wording.** Docstring and report text say "PR task" and "build
      task" where they mean the new layout; legacy work-issue and owner-review
      layouts stay named as legacy. Update any test asserting the old report
      line.

- [ ] **Step 4: Run** both suites. Expected: PASS.

- [ ] **Step 5: Commit**
      `refactor(asana-sync): describe PR tasks under the build task`

### Task 6: `cube-validation` and `cube-validation-answers` skills

**Files:**

- Modify: `.claude/skills/cube-validation/SKILL.md` (frontmatter description,
  steps 7, 8, 9 and "Closing", lines ~331-480)
- Modify: `.claude/skills/cube-validation-answers/SKILL.md` (whole file)

Content (the spec's _Skill and guide changes_ → `cube-validation` and
`cube-validation-answers`, plus _The approval subtask format_ and _Decisions_):

- [ ] **Step 1: `cube-validation`.**
  - Description triggers: "pick up the approved answers for <dashboard>"
    replaces "pick up the answers on #N".
  - Step 7: a `fix_source` call gets a subtask under the fixes task
    (`tasks.dashboard_fix`), not a GitHub issue; only a Cube-fix issue
    (`tasks.cube_fix`, 1 per domain) says `Refs #<validate>`.
  - Step 8, in order: `tasks:` block; `ask-owner`; commit and push the
    `reviews/` files; show the draft; post with `mcp__github__add_issue_comment`
    on the validate issue (follow-up comment files in order); fill in
    `owner-subtasks.md` with the analyst (proposed answer, label, reason; for
    `(fix the source)` create the fix-source task under the fixes task first,
    its link as line 4); create the decisions task if missing (`Type: Decision`)
    and 1 approval subtask per question under it (`create_tasks`,
    `resource_subtype: approval`, assigned to the owner); make the validate task
    depend on each (`update_tasks` `add_dependencies`); set each question's
    decisions' `task` to its subtask link and commit; re-render and edit the
    comment
    (`gh api -X PATCH repos/TEAMSchools/teamster/issues/comments/<id> -F body=@<file>`).
    A later round for the same domain edits that comment.
  - Step 9, written so a scheduled job could follow it unchanged: list the
    decisions task's subtasks; keep those whose line 2 starts with `Q` and whose
    `approval_status` is `approved` (never read `completed`: Asana completes
    approve, reject and request changes alike); skip one when every decision on
    its line 2 already carries `(approved: <its link>)`; build the answers file
    (question and decisions from line 2, call from the label, note from line 1,
    approval from the subtask link, task from line 4 for `fix_source`);
    `record-answers <files> --answers <file>`, show, then `--yes`; draft the
    recording commit on the dashboard's open validation PR, else a new PR with
    `Refs #<validate>`. Changes requested or rejected: tell the analyst, write
    nothing. A subtask whose decisions are gone or no longer `domain_owner`:
    list it for the analyst every run, never record it.
  - Closing: no wave or owner review issues; the validate issue closes with the
    results PR once every question is recorded and nothing is left with the
    analyst or uncovered.

- [ ] **Step 2: `cube-validation-answers`.** Rewrite the description and steps
      to: find the latest `## <domain> owner review` comment on the validate
      issue (or the one the owner names); read the linked questions JSON at its
      commit; walk each question as today (steps 2-4 and the masking rules
      stay); then show the matching approval subtask's proposed answer (match by
      the decision ids on its line 2); per subtask, on the owner's confirmation,
      set `approval_status: approved`, or `changes_requested` plus a comment
      with the owner's note (`add_comment`), through the Asana MCP, or the owner
      does it in Asana. Never create a subtask. Remove the answers comment
      section and step 5 (the `fix_source` GitHub issue). Keep 1 line for a
      legacy owner review issue: read it as before, and send the owner to the
      analyst.

- [ ] **Step 3: Lint** both files (Global Constraints). Fix findings.

- [ ] **Step 4: Commit**
      `docs(claude): cube-validation skills use the owner comment and approval subtasks`

### Task 7: `cube-builder` skill

**Files:**

- Modify: `.claude/skills/cube-builder/SKILL.md` (whole file)

Content (spec _The tracking model_ and _Skill and guide changes_ →
`cube-builder`):

- [ ] **Step 1: Rewrite.**
  - Intro and Rules: 2 issues (build issue, validate issue); "hub" becomes
    "build issue" everywhere; no work, wave or owner review issues; never a
    placeholder task for a planned PR.
  - Asana layout rule: the tree in spec _Asana_, including the decisions task,
    the fixes task, and the dependencies (build task ← each PR task; Cube PR
    task ← its dbt PR task; validate task ← build task and each open owner
    approval subtask).
  - _Items shared across dashboards_: "work issue" becomes "PR"; a shared PR
    nests under the first dashboard's build task (earliest due, then build issue
    opened first) and every other dashboard's build task depends on it.
  - Kickoff: open the 2 issues; both bodies link the dashboard's Asana task; the
    validate issue's body names the build issue.
  - Sheet map: `blocked by` names a planned PR row in the plan, not an issue.
  - Plan: drop the work-issue and wave steps; the build issue body holds the
    planned PRs (type, table or view, owner, fields); a `needs a decision` sheet
    gets an approval subtask (title the proposed answer, no label; line 2
    `Plan · <sheet> · #<build issue>`).
  - Build: every PR says `Refs #<build issue>`; branches use the no-issue form.
  - Sweep, written so a scheduled job could copy it: list PRs and issues that
    ref the build or validate issue; nest each PR task under its build task;
    move its rows under it; set the dependencies; complete the task of a merged
    PR or closed issue; report what it could not place.
  - Midway check: an open PR found → a nested PR task; a need with no PR → a
    planned-PR row in the build issue, or a decision subtask.
  - Close-out and Finish: no work issue tasks or waves; validation runs once,
    after the last build PR merges; the build issue closes by hand once the last
    PR merges and the sheet map is complete.

- [ ] **Step 2: Lint** (Global Constraints). Fix findings.

- [ ] **Step 3: Commit**
      `docs(claude): cube-builder tracks a build with 2 issues and nested PR tasks`

### Task 8: Guides and the scripts catalog

**Files:**

- Modify: `docs/guides/cube-dashboard-build.md` (sections _Where the work shows
  up_ through _Starting from a dashboard already in progress_; rename _Validate
  a wave_ to _Validate_)
- Modify: `docs/guides/cube-validation.md` (_Decisions_, _The owner's side_, any
  mention of the owner review issue)
- Modify: `scripts/CLAUDE.md` (`cube_validation/` row: "`ask-owner` drafts the
  owner-review comment and 1 approval subtask draft per question")

- [ ] **Step 1: Rewrite** the guides to match Tasks 6 and 7, for analysts (plain
      language, what they see in GitHub and Asana). _Starting from a dashboard
      already in progress_: close open wave issues into the validate issue (as
      Literacy's 2 waves closed into #6671), leave open work issues until their
      PRs merge, use the new flow from the next step.

- [ ] **Step 2: Verify**
      `rg -n -i "wave issue|work issue|owner review issue" docs/guides/cube-dashboard-build.md docs/guides/cube-validation.md .claude/skills/cube-builder .claude/skills/cube-validation .claude/skills/cube-validation-answers scripts/CLAUDE.md`
      returns only lines that name them as legacy.

- [ ] **Step 3: Lint** (Global Constraints) and
      `uv run --group docs mkdocs build --strict 2>&1 | tail -n 5` if the `docs`
      group exists; else skip and say so.

- [ ] **Step 4: Commit**
      `docs(cube): guides describe 2-issue builds and owner approval subtasks`
