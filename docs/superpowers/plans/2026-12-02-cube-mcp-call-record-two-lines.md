# Cube MCP call record, PR 1 revision (2 lines) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every call to all 7 Cube MCP tools writes 2 stderr lines: a long-lived
line with no free text and masked filter values, and a 30-day line with the
text, joined on `cube_request_id`.

**Architecture:** The branch already records `meta`, `load` and `sql` as 1 line
through `_recorded()` and `_CallRecord` (the 2026-10-08 plan). This plan merges
`main` (which added 4 tools), then splits the row into `call_row()` and
`text_row()`, removes the free-text switch, adds `query_shape` masked by Cube's
`contains_pii` tag read from the cached `meta` catalog, and wraps the 4 new
tools.

**Tech Stack:** Python 3.13, `mcp` SDK 2.x (`MCPServer`), `httpx`, pytest. No
new dependencies.

**Spec:** `docs/superpowers/specs/2026-10-01-cube-mcp-call-record-design.md`.
Its _Revision 2026-12-01_ section wins over every later section.

**Worktree:**
`/workspaces/teamster/.claude/worktrees/cristinabaldor/feat/claude-cube-mcp-call-record`,
branch `cristinabaldor/feat/claude-cube-mcp-call-record`. Run every command from
that directory.

## Global Constraints

- Everything server-side stays in `src/cube/mcp/server.py`: the Dockerfile
  copies only that file, and the tests load it by path.
- 2 lines per call, each `{"event": <event>, "severity": "INFO", **row}`:
  `cube_mcp_call` with keys equal to `CALL_RECORD_FIELDS` exactly, in order, and
  `cube_mcp_call_text` with keys equal to `CALL_TEXT_FIELDS` exactly, in order.
- No switch. `CUBE_MCP_LOG_FREE_TEXT` and `LOG_FREE_TEXT` are deleted;
  `question` and `assumptions` always reach the text line.
- The long-lived line never holds `question`, `assumptions`, `query_json`,
  `error_message`, or an unmasked filter value.
- A filter value or `dateRange` is kept in `query_shape` only when its member's
  catalog entry has
  `meta.get("contains_pii", meta.get("containsPii")) is False`. Masked values
  become the string `"[masked]"`; a masked `values` list keeps its length.
- The logging path never fetches `/meta`. It reads the caller's cached full
  catalog only; no cache means every value is masked.
- Never log response rows. Each text field is cut at 10,000 characters.
- Keep each field's JSON type fixed; absent is `null`, never `""` or `[]`.
- `session_id` is added to the result of `meta`, `load`, `dry_run` and `cubesql`
  only. Every tool except `meta` accepts `question`; only `load` accepts
  `assumptions`; every tool accepts `session_id`.
- A tool's own result or exception passes through unchanged apart from the added
  `session_id`. The cached `meta` payload is never modified.
- Tests: `uv run pytest tests/cube/test_mcp_server.py -v 2>&1 | tail -n 30`.
  Never bare `uv run pytest`.
- Never paste a real `question` or `query_json` value into a commit, PR or
  issue.

## Review Focus

1. **The catalog cache is cold or expired** (1-hour TTL, a new Cloud Run
   instance, or a session that never called `meta`). Every value must mask.
   Test: `test_query_shape_masks_everything_without_a_fresh_catalog` (Task 3).
2. **A tag that is not boolean `false`**: the string `"false"`, `0`, or `null`.
   Each must mask. Test: `test_query_shape_keeps_only_boolean_false` (Task 3).
3. **A malformed query** (filters as a dict, `values` as a string, `dateRange`
   as a number, non-dict entries). Masking must not raise, and both lines still
   write. Tests: `test_query_shape_tolerates_malformed_queries` (Task 3) and
   `test_malformed_query_still_writes_both_lines` (Task 3).
4. **1 line fails to serialize.** The other line still writes and the tool still
   returns. Test: `test_text_line_failure_still_writes_call_line` (Task 2).
5. **A Cube error that echoes a filter value.** The value reaches only the text
   line. Test: `test_cube_error_splits_type_and_message` (Task 2).

---

### Task 1: Merge `origin/main` into the branch

The branch is about 2,200 commits behind. `main` added `dry_run`, `cubesql`,
`convert_query` and `graphql_to_json`, rewrote `_request` around
`asyncio.timeout` and `ToolError`, gave `sql` a string form and `full`, and
added `_with_empty_result_note` to `load`.

**Files:**

- Modify: `src/cube/mcp/server.py`, `tests/cube/test_mcp_server.py`,
  `docs/guides/cube.md`, `src/cube/mcp/CLAUDE.md`

**Interfaces:**

- Produces:
  `_is_empty_result(payload: dict[str, Any], query: dict[str, Any]) -> bool`,
  used by `_with_empty_result_note` and by the record's `outcome`.
- Produces: all 7 tools on `main`'s signatures, with `meta`, `load` and `sql`
  still wrapped in `_recorded()`.

- [ ] **Step 1: Invoke `resuming-a-branch`**, then
      `git -C <worktree> fetch origin && git -C <worktree> merge origin/main`.

- [ ] **Step 2: Resolve `server.py` by these rules**

  - `_request`: `main`'s body (`raw`, `asyncio.timeout`, `ToolError`,
    `_deadline_message`) inside the branch's outer `try`/`finally` that sends
    `x-request-id` from `_current_call` and adds `latency_ms`.
  - `MissingUserEmailError`: `main`'s base class (`ToolError`).
  - `meta`: `main`'s docstring, the branch's `session_id` parameter,
    `_recorded()` wrapper and `_meta_payload()` helper.
  - `load`: the 2026-10-08 plan's Task 8 Step 2 exactly. Extract
    `_is_empty_result` from `_with_empty_result_note`; `outcome` is `empty` when
    `_is_empty_result(self.result, self.query)` is true; the tool returns
    `{**_with_empty_result_note(result, query), "session_id": ...}`.
  - `sql`: `main`'s signature and body, plus `question` and `session_id`
    parameters and the `_recorded()` wrapper. Pass `query=sent` when `query` is
    a dict and `query=None` when it is a string. Return `main`'s result
    unchanged, with no `session_id`: it can be a list.
  - Keep the "Every call is recorded…" paragraph on `load` and `sql`.

- [ ] **Step 3: Resolve the other files.** Tests: keep both sides; the branch's
      `test_each_tool_logs_one_allowlisted_record` no longer expects
      `session_id` in `sql`'s result. `docs/guides/cube.md`: keep both sides.
      `src/cube/mcp/CLAUDE.md`: `main`'s 7-tool list plus the branch's
      call-record bullet.

- [ ] **Step 4: Add `test_ungrouped_all_null_row_logs_as_empty`** from the
      2026-10-08 plan's Task 8 Step 3.

- [ ] **Step 5: Run the suite.** Expected: all PASS.

- [ ] **Step 6: Check the merge touched only these files:**
      `git -C <worktree> diff origin/main --stat` lists only files the branch
      already changed before the merge, plus this plan.

- [ ] **Step 7: Commit the merge and push.**

---

### Task 2: Split the record into 2 lines and drop the switch

**Files:**

- Modify: `src/cube/mcp/server.py` (call-record block, `_request`, `_recorded`,
  `meta`/`load`/`sql` bodies)
- Modify: `.github/workflows/deploy-cube-mcp.yaml` (drop
  `CUBE_MCP_LOG_FREE_TEXT=false` and its comment; keep `SERVER_SHA`)
- Test: `tests/cube/test_mcp_server.py`

**Interfaces:**

- Produces:
  - `CALL_RECORD_EVENT = "cube_mcp_call"`,
    `CALL_TEXT_EVENT = "cube_mcp_call_text"`
  - `CALL_RECORD_FIELDS = ("cube_request_id", "ts", "tool", "session_id", "session_id_minted", "email", "client", "has_question", "views_referenced", "members_referenced", "query_shape", "outcome", "error_type", "external", "used_pre_aggregations", "last_refresh_time", "row_count", "response_bytes", "latency_ms", "server_sha")`
  - `CALL_TEXT_FIELDS = ("cube_request_id", "ts", "tool", "session_id", "question", "assumptions", "query_json", "error_message")`
  - `_CallRecord` gains `query_text: str | None = None`,
    `error_type: str | None = None`, `http_status: int | None = None`,
    `response_bytes: int | None = None`. `row()` is replaced by
    `call_row() -> dict[str, Any]` and `text_row() -> dict[str, Any]`.
  - `_response_bytes(result: Any) -> int`
  - In this task `call_row()` emits `query_shape: None`; Task 3 fills it.

- [ ] **Step 1: Write the failing tests.** Replace `_call_records` with
      `_logged(capsys) -> tuple[list[dict], list[dict]]` (call lines, text
      lines, matched on `event ==`), and keep `_call_records` as
      `_logged(capsys)[0]`. Drop `CUBE_MCP_LOG_FREE_TEXT` from `_stdio_server`.
      Delete the 3 switch tests
      (`test_row_drops_free_text_when_the_switch_is_off`,
      `test_row_keeps_free_text_when_the_switch_is_on`,
      `test_question_and_assumptions_follow_the_switch`). Add:

```python
def test_each_tool_logs_two_allowlisted_lines(...):
    # meta, load, sql(dict) on the fake cube
    calls, texts = _logged(capsys)
    for call, text in zip(calls, texts, strict=True):
        assert set(call) - CALL_RECORD_ENVELOPE == set(server.CALL_RECORD_FIELDS)
        assert set(text) - CALL_RECORD_ENVELOPE == set(server.CALL_TEXT_FIELDS)
        for key in ("cube_request_id", "ts", "tool", "session_id"):
            assert call[key] == text[key]

def test_free_text_reaches_only_the_text_line(...):
    # load(question="Q-MARKER-1", assumptions="A-MARKER-1")
    [call], [text] = _logged(capsys)
    assert text["question"] == "Q-MARKER-1"
    assert text["assumptions"] == "A-MARKER-1"
    assert call["has_question"] is True
    assert "MARKER" not in json.dumps(call)

def test_blank_question_is_not_a_question(...):
    # load(question="   ")  ->  call["has_question"] is False

def test_cube_error_splits_type_and_message(...):
    # a fake httpx client answering 500 with body "boom STUDENT-MARKER"
    [call], [text] = _logged(capsys)
    assert call["outcome"] == "error"
    assert call["error_type"] == "ToolError:500"
    assert "STUDENT-MARKER" in text["error_message"]
    assert "STUDENT-MARKER" not in json.dumps(call)

def test_cancelled_call_error_type(...):
    # existing cancelled-call test: call["error_type"] == "CancelledError",
    # text["error_message"] == "cancelled"

def test_response_bytes_matches_the_returned_payload(...):
    out = asyncio.run(server.load(...))
    [call], _ = _logged(capsys)
    assert call["response_bytes"] == len(json.dumps(out, default=str).encode("utf-8"))

def test_text_line_failure_still_writes_call_line(...):
    # monkeypatch _CallRecord.text_row to raise
    # load still returns its result; exactly 1 call line, 0 text lines

def test_text_line_clips_long_text(...):
    # question of 20_000 chars -> len(text["question"]) == 10_000
```

Update `test_load_never_logs_response_rows` to assert the marker is absent from
all of stderr, both events, and to match lines on `event ==`.

- [ ] **Step 2: Run them.** Expected: FAIL (`CALL_TEXT_FIELDS` undefined).

- [ ] **Step 3: Implement.**

  - `call_row()` and `text_row()` as the interfaces above. `has_question` is
    `bool(self.question and self.question.strip())`. `query_json` is
    `_clip(self.query_text)` when `query_text` is set, else
    `_clip(json.dumps(self.query, sort_keys=True, default=str))`, else `None`.
  - `_emit_call_record` writes the call line, then the text line, each inside
    its own `contextlib.suppress(Exception)`.
  - `_request` sets `call.http_status = response.status_code` before raising on
    a status of 400 or more.
  - `_recorded` sets `error_type` to `"CancelledError"` on cancel; otherwise
    `type(exc).__name__`, plus `f":{record.http_status}"` when set.
  - `meta`, `load` and `sql` set `record.response_bytes = _response_bytes(out)`
    on the value they return, after adding `session_id`.

- [ ] **Step 4: Run the suite.** Expected: all PASS.

- [ ] **Step 5: Commit**:
      `feat(cube): split the MCP call record into a long-lived and a 30-day line`.

---

### Task 3: `query_shape`, masked by Cube's PII tag

**Files:**

- Modify: `src/cube/mcp/server.py` (call-record block)
- Test: `tests/cube/test_mcp_server.py`

**Interfaces:**

- Consumes: `_read_meta_cache(email, "all", force_refresh=False)`,
  `_write_meta_cache` (tests), `_CallRecord.call_row()` from Task 2.
- Produces:
  - `MASKED_VALUE = "[masked]"`
  - `_pii_free_members(email: str | None) -> frozenset[str]`: names of every
    measure, dimension and segment in the cached full catalog whose `meta` tag
    is boolean `False`. Empty when `email` is `None` or nothing is cached.
  - `_query_shape(query: dict[str, Any] | None, keep: frozenset[str]) -> str | None`:
    `json.dumps(..., sort_keys=True, default=str)` of a masked copy; `None` for
    `None`.
  - `call_row()` sets
    `query_shape = _query_shape(self.query, _pii_free_members(self.email))`.

- [ ] **Step 1: Write the failing tests.** Seed the catalog with
      `server._write_meta_cache("engineer@apps.teamschools.org", "all", CATALOG)`,
      where `CATALOG` holds 1 view `v` with dimensions `v.student_number` (no
      `meta`), `v.birth_date` (`{"contains_pii": True}`),
      `v.dates_academic_year` (`{"contains_pii": False}`), `v.region`
      (`{"containsPii": False}`), `v.flag_str` (`{"contains_pii": "false"}`),
      `v.flag_zero` (`{"contains_pii": 0}`), and measure `v.count`.

```python
def test_query_shape_masks_by_tag(...):
    query = {
        "measures": ["v.count"],
        "filters": [
            {"member": "v.student_number", "operator": "equals", "values": ["S1", "S2"]},
            {"member": "v.dates_academic_year", "operator": "equals", "values": ["2025"]},
            {"or": [{"member": "v.region", "operator": "equals", "values": ["Camden"]},
                    {"member": "v.birth_date", "operator": "set"}]},
        ],
        "timeDimensions": [{"dimension": "v.birth_date", "dateRange": ["2010-01-01", "2010-01-01"]}],
        "order": {"v.count": "desc"}, "limit": 10,
    }
    shape = json.loads(server._query_shape(query, server._pii_free_members(EMAIL)))
    assert shape["filters"][0]["values"] == ["[masked]", "[masked]"]
    assert shape["filters"][1]["values"] == ["2025"]
    assert shape["filters"][2]["or"][0]["values"] == ["Camden"]   # camelCase tag
    assert shape["timeDimensions"][0]["dateRange"] == "[masked]"
    assert shape["order"] == {"v.count": "desc"} and shape["limit"] == 10

def test_query_shape_keeps_only_boolean_false(...):
    # v.flag_str and v.flag_zero filter values -> ["[masked]"]

def test_query_shape_masks_everything_without_a_fresh_catalog(...):
    # no cache -> dates_academic_year masked;
    # cache entry with expires_at in the past -> masked;
    # email None -> masked

def test_query_shape_tolerates_malformed_queries(...):
    # never raises, always returns a string:
    # filters={"member": ...}        -> "filters": "[masked]"
    # filters=[1, "x"]               -> "filters": ["[masked]", "[masked]"]
    # values="S1" on v.student_number -> "values": "[masked]"
    # dateRange=5                    -> "dateRange": "[masked]"

def test_malformed_query_still_writes_both_lines(...):
    # update the existing test_malformed_query_still_writes_its_record

def test_load_call_line_never_holds_an_untagged_value(...):
    # load with a v.student_number filter value "S-MARKER-9"
    [call], [text] = _logged(capsys)
    assert "S-MARKER-9" not in json.dumps(call)
    assert "S-MARKER-9" in text["query_json"]
```

- [ ] **Step 2: Run them.** Expected: FAIL (`_query_shape` undefined).

- [ ] **Step 3: Implement** `_pii_free_members`, `_query_shape` and the
      `call_row()` line. Masking walks `filters` recursively through `and` and
      `or`; a filter's member is `member` or `dimension`. A list `values`
      becomes `[MASKED_VALUE] * len(values)`; any other `values` becomes
      `MASKED_VALUE`. A `timeDimensions` entry's `dateRange` and
      `compareDateRange` become `MASKED_VALUE`, whatever their type. A `filters`
      that is not a list becomes `MASKED_VALUE`, and so does any filter entry
      that is not a dict: either could hold a raw value. Never mutate
      `self.query`.

- [ ] **Step 4: Run the suite.** Expected: all PASS.

- [ ] **Step 5: Commit**:
      `feat(cube): log a query shape with values masked by Cube's PII tag`.

---

### Task 4: Record the other 4 tools and `sql`'s string form

**Files:**

- Modify: `src/cube/mcp/server.py` (`sql`, `dry_run`, `cubesql`,
  `convert_query`, `graphql_to_json`, `_CallRecord.call_row()`)
- Test: `tests/cube/test_mcp_server.py`

**Interfaces:**

- Consumes: `_recorded()`, `_response_bytes`, `_CallRecord.query_text`.
- Produces the final signatures; every new parameter defaults to `None`:
  - `sql(ctx, query: dict[str, Any] | str, full: bool = False, question: str | None = None, session_id: str | None = None)`
  - `dry_run(ctx, query: dict[str, Any], full: bool = False, question: str | None = None, session_id: str | None = None)`
  - `cubesql(ctx, query: str, timezone: str | None = None, question: str | None = None, session_id: str | None = None)`
  - `convert_query(ctx, sql: str, question: str | None = None, session_id: str | None = None)`
  - `graphql_to_json(ctx, query: str, variables: dict[str, Any] | None = None, question: str | None = None, session_id: str | None = None)`

| Tool              | `record.query`                        | `record.query_text` | `session_id` in result |
| ----------------- | ------------------------------------- | ------------------- | ---------------------- |
| `sql`, dict       | query sent                            | —                   | no                     |
| `sql`, string     | —                                     | the SQL             | no                     |
| `dry_run`         | query sent                            | —                   | yes                    |
| `cubesql`         | —                                     | the SQL             | yes                    |
| `convert_query`   | `body["query"]` if a dict, on success | the SQL             | no                     |
| `graphql_to_json` | `body["jsonQuery"]`, on success       | the GraphQL         | no                     |

`call_row()` computes the load summary for `cubesql` as well as `load`
(`_load_summary` reads the same keys), and `outcome` is `empty` for `cubesql`
when `row_count == 0`.

- [ ] **Step 1: Write the failing tests.**

```python
@pytest.mark.parametrize("tool", ["meta", "load", "sql", "dry_run", "cubesql", "convert_query", "graphql_to_json"])
def test_every_tool_writes_both_lines(tool, ...):
    # 1 call line and 1 text line, with matching cube_request_id

def test_session_id_returned_only_where_the_model_reads_it(...):
    # "session_id" in result for meta, load, dry_run, cubesql;
    # not in result for sql, convert_query, graphql_to_json

def test_text_input_tools_log_text_and_no_shape(...):
    # cubesql("SELECT 1") and sql("SELECT 1"):
    # text["query_json"] == "SELECT 1"; call["query_shape"] is None;
    # call["members_referenced"] is None; call["views_referenced"] is None

def test_convert_tools_take_members_from_the_returned_query(...):
    # convert_query returns {"query": {"measures": ["v.m"]}}:
    # call["members_referenced"] == ["v.m"]; text["query_json"] == the SQL

def test_cubesql_logs_rows_and_empty(...):
    # CUBESQL_STREAM -> call["row_count"] == 3; a zero-row stream -> "empty"
```

Update `main`'s `dry_run` and `cubesql` tests that compare a whole result to
allow the added `session_id` key.

- [ ] **Step 2: Run them.** Expected: FAIL.

- [ ] **Step 3: Implement.** Wrap each body in `_recorded()` as the table says,
      set `record.result` for `cubesql`, and set `record.response_bytes` on the
      value returned. Add this paragraph to the 5 docstrings, and keep `load`'s
      existing one, which also asks for `assumptions`:

  > Every call is recorded for the data team, never with result rows. Pass
  > `question`: the person's question, verbatim, and the same text on every call
  > made for it. If an earlier cube response in this conversation gave you a
  > `session_id`, pass it.

- [ ] **Step 4: Run the suite.** Expected: all PASS.

- [ ] **Step 5: Commit**: `feat(cube): record every Cube MCP tool call`.

---

### Task 5: Sink guide and the server's CLAUDE.md

**Files:**

- Modify: `docs/guides/cube.md` (_MCP call record_)
- Modify: `src/cube/mcp/CLAUDE.md` (the call-record bullet)

- [ ] **Step 1: Check the `gcloud` flags before writing them.** Run
      `gcloud logging sinks update --help | grep -A4 add-exclusion`. Expected:
      `--add-exclusion` takes `name=…,filter=…`.

- [ ] **Step 2: Rewrite the guide section.** It covers, in order:
  1. Dataset `cube_mcp_logs`, 730-day partition expiration (as today).
  2. Dataset `cube_mcp_text`, 30-day partition expiration.
  3. Sink `cube-mcp-calls`, filter ending `jsonPayload.event="cube_mcp_call"`
     (as today).
  4. Sink `cube-mcp-call-text` to `cube_mcp_text`, filter ending
     `jsonPayload.event="cube_mcp_call_text"`, `--use-partitioned-tables`.
  5. Each writer identity gets `roles/bigquery.dataEditor` on its own dataset.
  6. `gcloud logging sinks update _Default --project=teamster-mcp --add-exclusion=name=cube-mcp-call-text,filter='jsonPayload.event="cube_mcp_call_text"'`.
  7. Create all of it before the server change deploys.

  Replace the "Free text is off" warning with 1 sentence: the text line holds
  what staff type, is kept 30 days, and is kept out of `_Default`, which would
  otherwise hold it 30 days on its own.

- [ ] **Step 3: Update the CLAUDE.md bullet**: 2 tuples (`CALL_RECORD_FIELDS`,
      `CALL_TEXT_FIELDS`), 2 events, and `stg_cube__mcp_calls` and
      `stg_cube__mcp_call_text` must match them. Keep the fixed-type rule.

- [ ] **Step 4: Lint.**
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix docs/guides/cube.md src/cube/mcp/CLAUDE.md .github/workflows/deploy-cube-mcp.yaml </dev/null`
      Expected: no issues.

- [ ] **Step 5: Commit**:
      `docs(cube): set up the 30-day text sink for the MCP call record`.

---

### Task 6: Check that the new tool text does not hurt query building

**Files:** none changed. This is a measurement.

- [ ] **Step 1: Read `src/cube/mcp/eval/README.md`** for the run command and how
      to point it at a server file.
- [ ] **Step 2: Run the eval on `main` and on this branch** with the same
      prompts, reps and model.
- [ ] **Step 3: Compare.** The branch passes if every family's score is within
      the `main` run's Wilson interval. If one drops outside, stop and report
      the family, both scores and both intervals; do not reword descriptions
      without the user.
- [ ] **Step 4: Keep the per-family scores** for the PR body.

---

### Task 7: Open the PR

- [ ] **Step 1: Run the suite once more.** Expected: all PASS.
- [ ] **Step 2: Push and open the PR** with `mcp__github__create_pull_request`,
      base `main`, body from `.github/pull_request_template.md`:
  - `Refs #5613` (not `Closes`: PR 2, the dbt models, follows).
  - _Reviewer Notes_: the 2 datasets, 2 sinks and the `_Default` exclusion are
    created by hand from `docs/guides/cube.md` before merge, by someone with
    admin on `teamster-mcp` and `teamster-332318`; values stay masked in the
    long-lived line until #6538's tags merge; the Task 6 scores.
  - No PII values.
- [ ] **Step 3: After the first production rows (post-merge)**, check and note
      on #5613 for PR 2:
  1. `ts` and `last_refresh_time` landed as STRING or TIMESTAMP.
  2. A real `usedPreAggregations` entry carries `preAggregationId` (#5557).
  3. The BigQuery job label `cube_request_id` equals the logged id or carries a
     suffix.
  4. No `cube_mcp_call_text` entry appears in `teamster-mcp`'s `_Default`
     bucket.
