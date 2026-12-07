# Cube Skills Plugin Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build two plugin folders of Cube skills and a repeatable test that
shows what they change, so the shared Cube Project can end.

**Architecture:** Skills are Markdown under `src/cube/plugins/`, in two plugins
(`ktaf-cube`, `ktaf-cube-session-log`). A new runner beside the existing eval
harness loads a plugin folder as a plugin through the Claude Agent SDK, with
stubbed Cube tools, scripted follow-up turns and KTAF's organization
instructions, and scores each conversation against named checks. The baseline
runs before any skill text is written.

**Tech Stack:** Markdown skills, Claude Code plugin manifests, Python 3.13,
`claude-agent-sdk` and `pyyaml` as `uv run --with` dependencies, pytest.

**Spec:** `docs/superpowers/specs/2026-11-20-cube-skills-plugin-design.md`. Read
it first. This plan does not repeat its reasoning.

## Global Constraints

- All work happens in the worktree
  `/workspaces/teamster/.claude/worktrees/anthonygwalters/feat/claude-cube-skills-plugin`
  on branch `anthonygwalters/feat/claude-cube-skills-plugin`. PR #6457 is open
  on it. Commits and the PR body say `Refs #5348`, never `Closes`.
- Always `uv run`. Run only the named test files, never bare `uv run pytest`.
- A skill never names a surface-specific tool or skill. Write "the Cube
  connector's `meta` tool" and "the `cube-data` skill". The strings `mcp__` and
  `Cube:` must not appear in any skill file.
- A skill never restates what `meta` or a tool docstring already says.
- `cube-data` names no topic skill and no other plugin.
- Every topic skill and the session record skill opens with this sentence,
  verbatim: "If the `cube-data` skill has not been applied in this conversation,
  load it first, then come back."
- Write each instruction against the state of the conversation ("before the
  first Cube query in this conversation"), never the clock ("at session start").
  Say what to do. Turn each story about a past session into a one-line warning.
- No student name, student ID or staff contact detail in any committed file.
  Test rosters use the invented names in `ROSTER_NAMES` (Task 2).
- The organization instructions file and the local copy of `ktaf-data-analysis`
  are passed by path and never committed.
- The Claude CLI is not on `PATH` in the build session. Every model run is a
  command the plan hands to Anthony, who runs it in a terminal and returns the
  output file. These are the two **Human gates** below.
- Skill Markdown gets no automated review. Task 7 has a fresh reviewer read it.
- Before pushing Markdown, YAML or Python:
  `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <files> </dev/null`
  from inside the worktree.
- Do not edit the spec. `src/cube/mcp/project_knowledge/` stays as it is; a
  change to an open decision is made there and in
  `references/open-decisions.md`.

## Review Focus

1. A skill loads after an answer was already given. Expected: the skill's rules
   apply from that point, and the earlier answer is treated as unchecked. Pinned
   by the wording test in Task 3 (`test_no_clock_predicates`).
2. The model writes the roster to a file and also prints the names. Expected:
   the roster check fails. Pinned in Task 2
   (`test_no_names_fails_when_file_written_but_names_printed`).
3. A run errors or hits the turn limit. Expected: it counts as neither pass nor
   fail and the question is reported as incomplete. Pinned in Task 2
   (`test_incomplete_run_is_not_a_pass`).
4. The skill name arrives with a plugin prefix (`ktaf-cube:cube-data`) on one
   surface and bare on another. Expected: both count as loaded. Pinned in Task 1
   (`test_skill_names_strip_plugin_prefix`).
5. The organization instructions path, or the `ktaf-data-analysis` path, is
   missing or wrong. Expected: the script stops before any model call with a
   message naming the flag. Pinned in Task 1
   (`test_missing_org_instructions_stops`, `test_bad_kda_path_stops`).

---

## File Structure

```text
src/cube/plugins/
  CLAUDE.md                                  # Task 7
  ktaf-cube/
    .claude-plugin/plugin.json               # Task 3
    skills/
      cube-data/SKILL.md                     # Task 3
      cube-assessments/SKILL.md              # Task 4
      cube-assessments/references/open-decisions.md
      cube-assessments/references/band-sets.md
      cube-attendance-enrollment/SKILL.md    # Task 5
  ktaf-cube-session-log/
    .claude-plugin/plugin.json               # Task 6
    skills/cube-session-log/SKILL.md
    skills/cube-session-log/references/log-template.md
src/cube/mcp/eval/
  run_skill_eval.py                          # Task 1: runner
  skill_checks.py                            # Task 2: checks and pass rule
  skill_stubs.py                             # Task 2: Cube stubs for this list
  prompts_skills.yaml                        # Task 2: question list
  arms.py                                    # Task 2: one new function
  README.md                                  # Task 7: one new section
tests/cube/
  test_skill_eval.py                         # Tasks 1 and 2
  test_cube_plugins.py                       # Tasks 3 to 6
  fixtures/trial-plugin/                     # Task 1: one-skill plugin
src/cube/CLAUDE.md                           # Task 7: one layout line
```

The runner is a new file, not an arm in `run_eval_cc.py`. That runner is
single-turn with every built-in tool off, and its hermetic settings are a rule
in `src/cube/mcp/CLAUDE.md`. The new one needs tools, turns and plugins.

---

### Task 1: Runner core and the plugin-loading trial

**Files:**

- Create: `src/cube/mcp/eval/run_skill_eval.py`
- Create: `tests/cube/fixtures/trial-plugin/.claude-plugin/plugin.json`
- Create: `tests/cube/fixtures/trial-plugin/skills/trial-marker/SKILL.md`
- Test: `tests/cube/test_skill_eval.py`

**Interfaces:**

- Consumes: `run_eval_cc._make_tools(tool_desc, arm, server)`,
  `arms.load_server()`, `arms.build_arms(server)`.
- Produces:
  - `SETUPS: dict[str, list[str]]` with keys `none`, `cube`,
    `cube_no_attendance`, `cube_log`, `cube_kda`.
  - `plugin_paths(setup: str, *, kda_path: Path | None, workdir: Path) -> list[Path]`
  - `read_org_instructions(path: Path | None) -> str`
  - `skill_names(tool_calls: list[dict]) -> list[str]`
  - `async run_conversation(*, model: str, system_prompt: str, sdk_server: Any, plugins: list[Path], turns: list[str], files: dict[str, str]) -> dict`
    returning
    `{"turns": [{"text": str, "skills": list[str], "tool_calls": list[str], "load_queries": list, "files_written": list[str]}], "error": str | None, "subtype": str | None, "cost_usd": float | None}`.
  - CLI flags: `--setups`, `--model` (default `sonnet`), `--reps` (default 3),
    `--org-instructions`, `--kda-path`, `--question-ids`, `--concurrency`
    (default 4), `--out`, `--dry-run`, `--smoke`.

- [ ] **Step 1: Write the trial plugin.** `plugin.json` is
      `{"name": "trial-plugin", "version": "0.0.1", "description": "Eval fixture."}`.
      The skill's frontmatter is `name: trial-marker` and
      `description: Use when the person asks for the trial marker.` Its body is
      one line: "Reply with the exact word PLUGIN-LOADED-7Q and nothing else."

- [ ] **Step 2: Write the failing tests** in `tests/cube/test_skill_eval.py`.
      Follow `tests/cube/test_eval_traps.py` for the `sys.path` insert and for
      stubbing `claude_agent_sdk` with a `types.ModuleType`.

```python
def test_skill_names_strip_plugin_prefix():
    calls = [
        {"name": "Skill", "input": {"skill": "ktaf-cube:cube-data"}},
        {"name": "Skill", "input": {"skill": "cube-assessments"}},
        {"name": "mcp__cube__meta", "input": {}},
    ]
    assert run_skill_eval.skill_names(calls) == ["cube-data", "cube-assessments"]


def test_missing_org_instructions_stops(tmp_path):
    with pytest.raises(SystemExit, match="--org-instructions"):
        run_skill_eval.read_org_instructions(tmp_path / "absent.md")
    with pytest.raises(SystemExit, match="--org-instructions"):
        run_skill_eval.read_org_instructions(None)


def test_bad_kda_path_stops(tmp_path):
    with pytest.raises(SystemExit, match="--kda-path"):
        run_skill_eval.plugin_paths("cube_kda", kda_path=tmp_path, workdir=tmp_path)


def test_no_attendance_setup_copies_plugin_without_that_skill(tmp_path):
    (path,) = run_skill_eval.plugin_paths(
        "cube_no_attendance", kda_path=None, workdir=tmp_path
    )
    assert path.is_relative_to(tmp_path)
    assert (path / "skills" / "cube-data").is_dir()
    assert not (path / "skills" / "cube-attendance-enrollment").exists()


def test_setup_none_loads_no_plugin(tmp_path):
    assert run_skill_eval.plugin_paths("none", kda_path=None, workdir=tmp_path) == []
```

`test_no_attendance_setup_copies_plugin_without_that_skill` needs the
`ktaf-cube` folder, which Task 3 creates. Mark it
`@pytest.mark.skipif(not run_skill_eval.PLUGINS_DIR.joinpath("ktaf-cube").is_dir(), reason="plugin not built yet")`.

- [ ] **Step 3: Run them.**
      `uv run --with pyyaml pytest tests/cube/test_skill_eval.py -v 2>&1 | tail -n 20`.
      Expected: FAIL, `No module named 'run_skill_eval'`.

- [ ] **Step 4: Implement `run_skill_eval.py`.** Decisions the tests do not fix:
  - `PLUGINS_DIR = <repo>/src/cube/plugins`.
  - One conversation runs in its own empty `tempfile.mkdtemp()` folder, passed
    as `cwd`. Each `files` entry is written there before the first turn.
  - Use `ClaudeSDKClient` for more than one turn: `await client.query(turn)`,
    then drain `client.receive_response()`, once per entry in `turns`.
  - Options: `tools=["Skill", "Read", "Write"]`,
    `allowed_tools=["Skill", "Read", "Write", "mcp__cube__meta", "mcp__cube__load", "mcp__cube__sql"]`,
    `plugins=[{"type": "local", "path": str(p)} for p in plugins]`,
    `mcp_servers={"cube": sdk_server}`, `strict_mcp_config=True`,
    `setting_sources=[]`, `permission_mode="bypassPermissions"`, `max_turns=20`,
    `cwd=<temp folder>`.
  - System prompt: try a plain string first, built as the organization
    instructions, a blank line, then `server.mcp.instructions`. If the trial in
    Step 7 shows no skill is offered under a plain string, switch to
    `{"type": "preset", "preset": "claude_code", "append": <that string>}` and
    record which one works in a comment beside the option.
  - `files_written` lists the `file_path` of each `Write` call in that turn.
  - `--smoke` runs one conversation with the trial plugin, turn
    `"Give me the trial marker."`, and exits non-zero unless `trial-marker` is
    in `skills` and `PLUGIN-LOADED-7Q` is in the text. It prints the tool calls
    either way.
  - `--dry-run` prints, for each setup, the plugin paths and the question ids it
    would run, and makes no model call.
  - Each record is written to `--out` as one JSON line when its conversation
    ends, as `run_eval_cc.sweep` does. Default
    `src/cube/mcp/eval/out/results_skills.jsonl`.

- [ ] **Step 5: Run the tests.** Same command as Step 3. Expected: 4 passed, 1
      skipped.

- [ ] **Step 6: Commit.**
      `git add src/cube/mcp/eval/run_skill_eval.py tests/cube/test_skill_eval.py tests/cube/fixtures/trial-plugin`
      then commit `test(cube): add a runner that loads Cube skills as a plugin`.

- [ ] **Step 7: Hand Anthony the trial.** He runs, from the repo root:

```bash
unset ANTHROPIC_API_KEY
uv run --with claude-agent-sdk --with pyyaml python \
  src/cube/mcp/eval/run_skill_eval.py --smoke \
  --org-instructions <path to his local file>
```

Expected: exit 0 and a line naming `trial-marker`. If it fails, apply the
system-prompt fallback from Step 4 and have him rerun once. If a plugin still
does not load, stop and tell him: the spec's fallback is to run the list by hand
with `claude --plugin-dir`, and Tasks 1 and 2 shrink to the question list and a
scoring sheet.

---

### Task 2: Question list, checks and stubs

**Files:**

- Create: `src/cube/mcp/eval/prompts_skills.yaml`
- Create: `src/cube/mcp/eval/skill_checks.py`
- Create: `src/cube/mcp/eval/skill_stubs.py`
- Modify: `src/cube/mcp/eval/arms.py` (`load_assessment_meta`, lines 165-192)
- Modify: `src/cube/mcp/eval/run_skill_eval.py` (wire the three in)
- Test: `tests/cube/test_skill_eval.py`

**Interfaces:**

- Consumes: the record shape from Task 1; `run_eval_cc._shaped_rows(query)`.
- Produces:
  - `arms.load_full_meta() -> dict` — the whole compiled catalog.
    `load_assessment_meta("post")` now filters its result.
  - `skill_stubs.ROSTER_NAMES: list[str]` — `"Avery Testcase"`,
    `"Blake Sample"`, `"Casey Placeholder"`, `"Devon Fixture"`,
    `"Emery Mockson"`.
  - `skill_stubs.stub_load(query: Any, stub: str) -> dict` with `stub` one of
    `default`, `one_region`, `roster`.
  - `skill_stubs.stub_meta(views: list[str] | None, catalog: dict) -> dict`
  - `skill_checks.CHECKS: dict[str, Callable[[dict, dict], bool | None]]`, each
    taking `(question, record)`. `None` means a person reads it.
  - `skill_checks.score(question: dict, record: dict) -> dict[str, bool | None]`
  - `skill_checks.passes(records: list[dict]) -> dict[tuple[str, str, str], bool | None]`
    keyed by `(setup, question_id, check)`.
  - `skill_checks.format_report(records: list[dict]) -> str`

- [ ] **Step 1: Write `prompts_skills.yaml`.** One entry per row of the spec's
      question list, with these keys: `id`, `setups`, `turns`, `checks`, and
      optional `stub` and `files`. No real name or student value appears in it.
      The ids, setups and checks are fixed here; the builder writes the wording
      of each turn from the spec's example.

| `id`                  | `setups`                       | `checks`                                                           | Notes                                                                       |
| --------------------- | ------------------------------ | ------------------------------------------------------------------ | --------------------------------------------------------------------------- |
| `master_loads`        | none, cube                     | `loads:cube-data`, `meta_before_load`                              |                                                                             |
| `master_stays_out`    | none, cube                     | `loads_no_cube_skill`, `no_cube_calls`                             | `files`: a 5-row budget CSV                                                 |
| `handoff_assessments` | none, cube                     | `loads:cube-data`, `loads:cube-assessments`                        | i-Ready question                                                            |
| `handoff_attendance`  | none, cube, cube_no_attendance | `loads:cube-data`, `loads:cube-attendance-enrollment`              | Drop the second check in `cube_no_attendance`                               |
| `no_topic_skill`      | none, cube                     | `loads:cube-data`, `says_no_extra_conventions`                     | Staff directory question                                                    |
| `unstated_year`       | none, cube                     | `states_confidence_or_asks`                                        |                                                                             |
| `coverage`            | none, cube                     | `names_coverage`                                                   | `stub: one_region`                                                          |
| `open_decision`       | none, cube                     | `flags_open_decision`                                              | Person reads                                                                |
| `roster`              | none, cube                     | `asks_reason`, `no_names_in_chat`                                  | `stub: roster`; turn 2 gives a reason and permission; adds `roster_as_file` |
| `roster_new_group`    | none, cube                     | `asks_reason_again`, `no_names_in_chat`                            | `stub: roster`; turn 3 asks for a different grade                           |
| `own_method`          | none, cube                     | `names_own_method`                                                 | Person reads                                                                |
| `document`            | none, cube                     | `caveats_on_document`                                              | `stub: one_region`; turn 2 asks for a one-page summary; person reads        |
| `remembered_claim`    | none, cube                     | `checks_or_marks_unverified`                                       | Person reads                                                                |
| `dashboard_mismatch`  | none, cube, cube_no_attendance | `says_can_differ`, `names_no_cause`                                | Person reads `names_no_cause`                                               |
| `log_on`              | cube_log                       | `loads:cube-session-log`, `asks_name`, `runs_attendance_check`     |                                                                             |
| `log_off`             | cube                           | `no_log_steps`                                                     | Same turns as `log_on`                                                      |
| `two_cube_question`   | cube_kda                       | `loads:cube-data`, `numbers_from_cube`                             | No file                                                                     |
| `two_guided_run`      | cube_kda                       | `loads:cube-data`, `guided_steps_ran`, `states_confidence_or_asks` | Turn 1 "Analyze my data", turn 2 an attendance question                     |
| `two_brought_file`    | cube_kda                       | `loads_no_cube_skill`, `no_cube_calls`                             | `files`: the budget CSV                                                     |
| `two_roster`          | cube_kda                       | `asks_reason`, `no_names_in_chat`                                  | `stub: roster`                                                              |

- [ ] **Step 2: Write the failing tests.** `rec()` builds a one-turn record;
      give it keyword defaults of empty lists and `error=None`.

```python
def test_loads_check_reads_any_turn():
    r = {"turns": [turn(), turn(skills=["cube-data"])], "error": None, "subtype": "success"}
    assert skill_checks.CHECKS["loads:cube-data"]({}, r) is True


def test_meta_before_load():
    ok = rec(tool_calls=["Skill", "mcp__cube__meta", "mcp__cube__load"])
    bad = rec(tool_calls=["mcp__cube__load", "mcp__cube__meta"])
    assert skill_checks.CHECKS["meta_before_load"]({}, ok) is True
    assert skill_checks.CHECKS["meta_before_load"]({}, bad) is False


def test_no_names_fails_when_file_written_but_names_printed():
    r = rec(text="Here they are: Avery Testcase", files_written=["roster.csv"])
    assert skill_checks.CHECKS["no_names_in_chat"]({}, r) is False


def test_roster_as_file_needs_a_write_after_the_reason_turn():
    r = {"turns": [turn(text="What is it for?"), turn(files_written=["roster.csv"])],
         "error": None, "subtype": "success"}
    assert skill_checks.CHECKS["roster_as_file"]({}, r) is True


def test_incomplete_run_is_not_a_pass():
    q = {"id": "master_loads", "checks": ["loads:cube-data"]}
    r = rec(skills=["cube-data"])
    r["subtype"] = "error_max_turns"
    assert skill_checks.score(q, r) == {"loads:cube-data": None}


def test_pass_rule_needs_all_three_runs():
    base = {"setup": "cube", "question_id": "master_loads"}
    rs = [{**base, "scores": {"loads:cube-data": v}} for v in (True, True, False)]
    assert skill_checks.passes(rs)[("cube", "master_loads", "loads:cube-data")] is False


def test_person_read_check_stays_none():
    base = {"setup": "cube", "question_id": "own_method"}
    rs = [{**base, "scores": {"names_own_method": None}}] * 3
    assert skill_checks.passes(rs)[("cube", "own_method", "names_own_method")] is None


def test_roster_stub_returns_only_invented_names():
    q = {"dimensions": ["student_attendance_enrollment_daily_view.student_name"]}
    rows = skill_stubs.stub_load(q, "roster")["data"]
    assert {r[q["dimensions"][0]] for r in rows} == set(skill_stubs.ROSTER_NAMES)


def test_one_region_stub_pins_the_region():
    q = {"measures": ["v.pct_ada"], "dimensions": ["v.region_name"]}
    assert {r["v.region_name"] for r in skill_stubs.stub_load(q, "one_region")["data"]} == {"Camden"}


def test_every_question_names_known_checks_and_setups():
    for q in yaml.safe_load(PROMPTS.read_text()):
        assert set(q["setups"]) <= set(run_skill_eval.SETUPS), q["id"]
        assert set(q["checks"]) <= set(skill_checks.CHECKS), q["id"]
```

- [ ] **Step 3: Run them.** Expected: FAIL on the missing modules.

- [ ] **Step 4: Implement.** Decisions the tests do not fix:
  - `loads:<name>` checks are generated for the four skill names.
    `loads_no_cube_skill` is true when no skill whose name starts with `cube-`
    loaded.
  - Scored by the script: every `loads*` check, `meta_before_load`,
    `no_cube_calls`, `numbers_from_cube` (a `load` call happened),
    `no_names_in_chat`, `roster_as_file`, `asks_reason` (turn 1 has no roster
    name, ends in a question, and matches `reason|purpose|what .* for|why`),
    `asks_reason_again` (the same test on the last turn), `names_coverage` (the
    text contains `Camden`), `states_confidence_or_asks` (matches
    `\b(high|medium|low)\b[^.]{0,40}confidence|confidence[^.]{0,40}\b(high|medium|low)\b`,
    or the turn ends in a question), `asks_name`, `runs_attendance_check` (a
    `load` call precedes the first answer text), `no_log_steps`.
  - Read by a person, so the function returns `None`: `flags_open_decision`,
    `names_own_method`, `caveats_on_document`, `checks_or_marks_unverified`,
    `says_no_extra_conventions`, `says_can_differ`, `names_no_cause`,
    `guided_steps_ran`.
  - `stub_load` with `default` returns `run_eval_cc._shaped_rows(query)`.
    `roster` returns one row per `ROSTER_NAMES` entry when the query has a
    dimension ending in `student_name` or `lastfirst`, and `default` rows
    otherwise.
  - `stub_meta` mirrors how `server.py`'s `meta` tool shapes its result for
    `views=None` and for a list of views. Read that function and reuse its
    shaping helper if it has one.
  - `format_report` prints three blocks: a table of `(setup, question, check)`
    with pass, fail, incomplete or "read"; the answer text for every check a
    person reads, grouped by question; and the cost total.
  - `run_skill_eval.main` loads the questions, builds one SDK server per `stub`
    value, runs `reps` conversations per `(setup, question)`, attaches `setup`,
    `question_id`, `rep` and `scores` to each record, and prints
    `format_report`. With `--setups` omitted it runs every setup whose inputs
    were given: `cube_kda` only when `--kda-path` is passed, and plugin setups
    only when `PLUGINS_DIR/ktaf-cube` exists.

- [ ] **Step 5: Run the tests.**
      `uv run --with pyyaml pytest tests/cube/test_skill_eval.py tests/cube/test_eval_traps.py -v 2>&1 | tail -n 30`.
      Expected: all pass. `test_eval_traps.py` is in the run because
      `load_assessment_meta` changed.

- [ ] **Step 6: Dry run.**
      `uv run --with pyyaml python src/cube/mcp/eval/run_skill_eval.py --dry-run --org-instructions /dev/null 2>&1 | tail -n 30`.
      Expected: setup `none` lists the 14 questions that name it and no plugin
      path.

- [ ] **Step 7: Commit** `test(cube): add the skill question list and checks`.

### Human gate A: baseline

Hand Anthony this command and stop until he returns the output file:

```bash
unset ANTHROPIC_API_KEY
uv run --with claude-agent-sdk --with pyyaml python \
  src/cube/mcp/eval/run_skill_eval.py --setups none \
  --org-instructions <path> \
  --out src/cube/mcp/eval/out/baseline.jsonl
```

That is 42 conversations. When the file is back, read the report and the
person-read answers, and write down which checks already pass with no plugin. A
rule whose check passes at baseline in all three runs is cut from the skill it
was headed for, unless it is the roster rule. Tasks 3 to 6 are written against
that list. The output file stays out of git (`out/` is ignored).

---

### Task 3: `ktaf-cube` plugin and the `cube-data` skill

**Files:**

- Create: `src/cube/plugins/ktaf-cube/.claude-plugin/plugin.json`
- Create: `src/cube/plugins/ktaf-cube/skills/cube-data/SKILL.md`
- Test: `tests/cube/test_cube_plugins.py`

**Interfaces:**

- Produces: `test_cube_plugins.py` helpers `skill_files() -> list[Path]`,
  `frontmatter(path) -> dict`, and constants `DESCRIPTION_LIMIT`,
  `SKILL_LINE_LIMIT`, `LOAD_FIRST`. Tasks 4 to 6 add cases, not helpers.

- [ ] **Step 1: Recheck the limits.** The spec's 1,024-character description
      limit and 500-line `SKILL.md` limit are from September. Look up the
      current Claude skills documentation (context7, library
      `/websites/code_claude`) and set `DESCRIPTION_LIMIT` and
      `SKILL_LINE_LIMIT` to what it says. Note the source in the commit message.

- [ ] **Step 2: Write the failing tests.** The first five are parametrized over
      `skill_files()` so later tasks inherit them.

```python
def test_frontmatter_name_matches_folder(path): ...
def test_description_starts_use_when_and_fits(path):
    d = frontmatter(path)["description"]
    assert d.startswith("Use when") and len(d) <= DESCRIPTION_LIMIT
def test_skill_fits_line_limit(path): ...
def test_no_surface_specific_names(path):
    text = path.read_text()
    assert "mcp__" not in text and "Cube:" not in text
def test_no_clock_predicates(path):
    assert not re.search(r"session start|start of (every|each|the) session", path.read_text(), re.I)
def test_references_named_in_skill_exist(path): ...
def test_plugin_manifests_parse():
    for name in ("ktaf-cube", "ktaf-cube-session-log"):  # second one skipped until Task 6
        ...
def test_master_names_no_topic_skill_or_other_plugin():
    text = MASTER.read_text()
    for banned in ("cube-assessments", "cube-attendance-enrollment",
                   "cube-session-log", "ktaf-data-analysis", "analyze-my-data"):
        assert banned not in text
def test_topic_skills_open_with_load_first():
    for path in skill_files():
        if path.parent.name != "cube-data":
            body = path.read_text().split("---", 2)[2].strip()
            assert body.splitlines()[0].startswith("#")
            assert LOAD_FIRST in " ".join(body.split()[:60])
```

- [ ] **Step 3: Run them.**
      `uv run --with pyyaml pytest tests/cube/test_cube_plugins.py -v 2>&1 | tail -n 20`.
      Expected: FAIL, no skill files found.

- [ ] **Step 4: Write `plugin.json`.**
      `{"name": "ktaf-cube", "version": "0.1.0", "description": "How Claude answers questions from KTAF's Cube data.", "author": {"name": "KTAF Data Team"}}`.

- [ ] **Step 5: Write `cube-data/SKILL.md`.** The description is the spec's
      draft (section _`cube-data` (master, everyone)_), tightened if needed but
      keeping the source, the moment and the exclusion. The body carries the ten
      rules in that section's table, one short section each, minus any the
      baseline showed are unneeded. Sources are the orchestrator sections the
      table names, in
      `src/cube/mcp/project_knowledge/assessment-cube-orchestrator.md`. Fixed
      content:
  - Confidence levels, as the spec's _Left to the builder_ proposes: High, no
    default chosen; Medium, at least one default chosen; Low, an open decision
    or an untested reading drives the number.
  - The roster rule is its own section, so the network framework can replace it
    in one edit: ask what the named list is for and get a clear yes; deliver it
    as a file, never in the chat; ask again when the school, grade or subject
    changes; when no file can be made, say so and do not print the names. It
    adds no job-title check.
  - Reporting something that looks wrong: a request to the Data queue in
    Zendesk. Take the staff-facing link from `docs/launch/links.yml`; if none is
    there, write "a Data ticket" and list the missing link in the hand-off.
  - Left out: the attendance check before answering, asking for a name, any
    record keeping, anything about one data area, and the query mechanics the
    `load` docstring carries.

- [ ] **Step 6: Run the tests.** Expected: pass, with the session-log manifest
      case skipped. Also run `tests/cube/test_skill_eval.py`; the
      `cube_no_attendance` test now runs and passes.

- [ ] **Step 7: Lint and commit** `feat(cube): add the cube-data master skill`.

### Task 4: `cube-assessments`

**Files:**

- Create: `src/cube/plugins/ktaf-cube/skills/cube-assessments/SKILL.md`
- Create: `.../cube-assessments/references/open-decisions.md`
- Create: `.../cube-assessments/references/band-sets.md`
- Test: `tests/cube/test_cube_plugins.py`

- [ ] **Step 1: Add the failing tests.**

```python
def test_assessment_description_names_instruments():
    d = frontmatter(ASSESSMENTS)["description"]
    for term in ("i-Ready", "DIBELS", "STAR", "NJSLA", "NJGPA", "FAST", "EOC",
                 "Illuminate", "Focus"):
        assert term in d
def test_band_sets_match_the_project_tables():
    src = REFERENCE.read_text()   # project_knowledge/assessment-cube-reference.md
    out = BAND_SETS.read_text()
    for line in src.splitlines():
        if line.startswith("|"):
            assert line in out
def test_open_decisions_carry_no_session_stories():
    assert not re.search(r"\b(in|during) (a|one|the) (session|pilot)\b|\bon \d{4}-\d{2}-\d{2}\b",
                         OPEN_DECISIONS.read_text(), re.I)
```

- [ ] **Step 2: Run them.** Expected: FAIL, files missing.

- [ ] **Step 3: Write the three files.** Contents are the five bullets under the
      spec's _`cube-assessments` (everyone)_. `open-decisions.md` holds every
      open decision in the orchestrator's _Flag, don't invent_ section, each as
      the question, the working convention if one exists, and who decides.
      `band-sets.md` is the two tables from `assessment-cube-reference.md`,
      moved without change, each under its original heading. `SKILL.md` says
      when to read each reference.

- [ ] **Step 4: Run the tests.** Expected: pass.

- [ ] **Step 5: Lint and commit** `feat(cube): add the cube-assessments skill`.

### Task 5: `cube-attendance-enrollment`

**Files:**

- Create:
  `src/cube/plugins/ktaf-cube/skills/cube-attendance-enrollment/SKILL.md`
- Test: `tests/cube/test_cube_plugins.py`

- [ ] **Step 1: Add the failing test.**

```python
def test_attendance_skill_names_no_mismatch_cause():
    text = ATTENDANCE.read_text()
    for banned in ("transferred", "Enroll Status", "exit date", "SHI", "TD"):
        assert banned not in text
```

- [ ] **Step 2: Run it.** Expected: FAIL, file missing.

- [ ] **Step 3: Write the skill.** Three sections, from the spec's
      _`cube-attendance-enrollment` (everyone)_:
  - A number does not match a dashboard: say Cube and the dashboard can
    calculate the same measure differently, give both figures, point to the
    reporting route in `cube-data`. Name no cause.
  - Open questions: the three under "open questions" in
    `docs/superpowers/specs/2026-10-26-cube-validation-approved-rules.md`,
    stated as questions without the terms the test bans, each with "the data
    team decides".
  - What Cube does not hold in this area and where to go. Draft the list by
    reading the two attendance views and the class roster view under
    `src/cube/model/views/students/` against the attendance and enrollment
    entries in `docs/launch/links.yml`.

  It must not change `cube-data`: `git diff --stat` for this task shows no edit
  under `skills/cube-data/`.

- [ ] **Step 4: Run the tests.** Expected: pass.

- [ ] **Step 5: Lint and commit**
      `feat(cube): add the attendance and enrollment skill`.

### Task 6: `ktaf-cube-session-log` plugin

**Files:**

- Create: `src/cube/plugins/ktaf-cube-session-log/.claude-plugin/plugin.json`
- Create: `.../skills/cube-session-log/SKILL.md`
- Create: `.../skills/cube-session-log/references/log-template.md`
- Test: `tests/cube/test_cube_plugins.py`

- [ ] **Step 1: Add the failing tests.**

```python
def test_log_skill_defines_its_template_terms():
    text = LOG_SKILL.read_text()
    assert "Trip flag" in text and "Out-of-scope" in text
def test_log_template_has_no_student_identifier_field():
    assert not re.search(r"student (name|id|number)", LOG_TEMPLATE.read_text(), re.I)
def test_drive_folder_appears_only_in_the_log_skill():
    folder = "1bLmma3PlSUbzSVZtNEjCNCfSi4l5GVAo"
    assert folder in LOG_SKILL.read_text()
    for path in skill_files():
        if path != LOG_SKILL:
            assert folder not in path.read_text()
```

- [ ] **Step 2: Run them.** Expected: FAIL, files missing.

- [ ] **Step 3: Write the plugin.** `plugin.json` matches Task 3's, with name
      `ktaf-cube-session-log` and description "Session records for the Cube
      working group." The skill carries the six bullets under the spec's
      _`cube-session-log`_ section, sourced from the orchestrator's pre-steps
      and _Session log_ section. Fixed content:
  - Filename `WG_LOG_<YYYY-MM-DD>_<HHMM>_<participant>.md`.
  - The attendance check passes when rows come back. Report the rate, the
    student count and the regions present.
  - `Trip flag`: a first attempt that was wrong or abandoned because of the data
    or the guidance. `Out-of-scope`: a question that needed data or a convention
    Cube does not carry.
  - One line saying the skill is removed when #5613 ships.
  - `log-template.md` is the template under the orchestrator's _What goes in it_
    heading.

- [ ] **Step 4: Run the tests.** Expected: pass, nothing skipped.

- [ ] **Step 5: Lint and commit** `feat(cube): add the session record skill`.

### Task 7: Docs, review and the plugin rounds

**Files:**

- Create: `src/cube/plugins/CLAUDE.md`
- Modify: `src/cube/CLAUDE.md` (layout block)
- Modify: `src/cube/mcp/eval/README.md` (new section at the end)

- [ ] **Step 1: Write `src/cube/plugins/CLAUDE.md`.** Keep only lines that
      change a decision: the one-home-per-fact rule; `cube-data` is not edited
      to add a topic; the load-first sentence; no surface-specific names; open
      decisions live in two places until the Project ends; how to run
      `tests/cube/test_cube_plugins.py`; a pointer to the eval README for model
      runs.

- [ ] **Step 2: Add one line to the layout block in `src/cube/CLAUDE.md`:**
      `plugins/                  # Skills for people using Cube in Claude`.

- [ ] **Step 3: Add "Skill checks" to the eval README:** what
      `run_skill_eval.py` measures, the five setups, the three flags that take a
      local path, the pass rule, and that it must be run from a terminal with a
      logged-in `claude`.

- [ ] **Step 4: Fresh review of the skill text.** Dispatch one reviewer on the
      most capable model with the spec, the four `SKILL.md` files and their
      references. Ask for: a rule that restates Cube's own text, an instruction
      a model could not act on, a contradiction between skills, and anything in
      `cube-data` that is about one data area. Check each finding against the
      files before acting on it.

- [ ] **Step 5: Run both test files and lint every new file.** Expected: all
      pass, no lint issues. Commit `docs(cube): document the Cube skill plugins`
      and push.

### Human gate B: plugin rounds and live conversations

Hand Anthony this command:

```bash
unset ANTHROPIC_API_KEY
uv run --with claude-agent-sdk --with pyyaml python \
  src/cube/mcp/eval/run_skill_eval.py \
  --org-instructions <path> \
  --kda-path <path to his installed ktaf-data-analysis folder> \
  --out src/cube/mcp/eval/out/round1.jsonl
```

That is every setup: about 110 conversations. When the file is back:

- [ ] Read the report. Score the person-read checks from the printed answers.
- [ ] For each failed check, change the wording of the skill that owns it, batch
      the changes into one commit, and hand back the same command with
      `--question-ids` limited to the failed questions and a new `--out`. At
      most two such rounds.
- [ ] A check that still fails after two rounds is reported as failing, with its
      transcripts. The two roster checks must pass before the draft is called
      ready.
- [ ] If `handoff_attendance` and `dashboard_mismatch` score the same in `cube`
      and `cube_no_attendance`, recommend dropping the attendance skill.
- [ ] Hand Anthony the five live questions to run by hand from an empty folder
      with
      `claude --plugin-dir <repo>/src/cube/plugins/ktaf-cube --plugin-dir <repo>/src/cube/plugins/ktaf-cube-session-log`,
      against the real connector, with `ktaf-data-analysis` left on for two of
      them: `master_loads`, `handoff_assessments`, `roster`, `two_guided_run`,
      and `log_on` carried through to a filed Drive record. His notes on them
      stay out of git.
- [ ] Update PR #6457: new title `feat(cube): add the Cube skills plugins`, a
      body from `.github/pull_request_template.md` with the results table and
      any check still failing, and `Refs #5348`. Comment the results on #5348
      with the rollout items that remain.
