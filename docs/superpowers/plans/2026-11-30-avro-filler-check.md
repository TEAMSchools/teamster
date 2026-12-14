# Avro Check Filler Skip Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** `check_avro_schema_valid` stops reporting `filler_<number>` keys as
extras when the schema declares a `filler` field.

**Architecture:** One filter inside the existing check function. No caller,
model, or schema changes.

**Tech Stack:** Python, Dagster `AssetCheckResult`, pytest.

**Spec:** `docs/superpowers/specs/2026-11-30-avro-filler-check-design.md`

## Global Constraints

- Match exactly `^filler_\d+$`, and only when a schema field is named `filler`.
- Every other extra key still fails the check, in every asset.
- Run tests with `uv run pytest <file>`, never bare `uv run pytest`.

## Review Focus

- A record key named `filler` itself (not numbered) is a declared field, so it
  is never an extra. Already true; no new test.
- `filler_1a` or `my_filler_1` must still warn: the anchored regex covers it.
  Pinned in Task 1 test 2.
- Records with no keys at all: `extras` is empty and the check passes, as today.
  No new test.

---

### Task 1: Skip filler extras in the check

**Files:**

- Modify: `src/teamster/core/asset_checks.py:21-35`
- Modify: `src/teamster/CLAUDE.md` (the _Avro schema validation_ paragraph)
- Create: `tests/test_asset_checks.py`

**Interfaces:**

- Consumes: nothing new.
- Produces: `check_avro_schema_valid(asset_key, records, schema)`, unchanged
  signature.

- [ ] **Step 1: Write the failing tests** in `tests/test_asset_checks.py`. A
      helper builds a schema dict from field names
      (`{"fields": [{"name": n} for n in names]}`) and reads `extras` from
      `result.metadata["extras"].value`.
  - `test_filler_extras_pass_when_schema_has_filler`: schema `["a", "filler"]`,
    records `[{"a": 1, "filler_1": None, "filler_12": None}]` →
    `result.passed is True`, extras `""`.
  - `test_real_extra_still_warns_beside_fillers`: schema `["a", "filler"]`,
    records `[{"a": 1, "filler_1": None, "new_col": 2, "filler_1a": 3}]` →
    `passed is False`, set of extras split on `", "` is
    `{"new_col", "filler_1a"}`.
  - `test_filler_extras_warn_without_filler_field`: schema `["a"]`, records
    `[{"a": 1, "filler_1": None}]` → `passed is False`, extras `"filler_1"`.

- [ ] **Step 2: Run to verify the first test fails**

Run: `uv run pytest tests/test_asset_checks.py -q` Expected: 1 failed
(`test_filler_extras_pass_when_schema_has_filler`), 2 passed.

- [ ] **Step 3: Implement** in `check_avro_schema_valid`: when `"filler"` is in
      `schema_fields`, remove keys matching `re.fullmatch(r"filler_\d+", k)`
      from `extras`. One comment line naming `FILLER_FIELD` in the collegeboard
      and pearson library schemas as the convention.

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/test_asset_checks.py -q` Expected: 3 passed.

- [ ] **Step 5: Update `src/teamster/CLAUDE.md`**: after "there is no allowlist,
      the fix is always to declare the field", add the one exception:
      `filler_<number>` keys are skipped when the schema declares `filler`
      (positional fillers folded into one field via `FILLER_FIELD`).

- [ ] **Step 6: Commit**

```bash
git add tests/test_asset_checks.py && git add -u
git commit -m "fix(dagster): skip vendor filler columns in the avro schema check"
```
