# Claude Managed Settings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development or superpowers:executing-plans to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** Install Claude Code's guard hooks and deny rules as a root-owned
managed settings file in the codespace, so neither the `vscode` user nor Claude
can change or remove them.

**Architecture:** The repo holds the source of truth
(`.claude/managed/managed-settings.json` plus the existing guard scripts in
`.claude/hooks/`). One install script copies them into `/etc/claude-code/`. The
codespace create script runs it as root before it removes `sudo`; the runner
image (#6835) will run the same script. This PR is phase 1: the project settings
file keeps its hooks and deny rules, so codespaces that have not rebuilt stay
guarded. Phase 2 (a follow-up PR) removes the duplicates from
`.claude/settings.json` and installs the managed file in CI.

**Tech Stack:** Bash, JSON, pytest.

**Spec:** Issue #6842 (body and "For Claude" section). Findings settled in the
session that opened this branch:

- Managed path on Linux: `/etc/claude-code/managed-settings.json`.
- `disableAllHooks` set in any non-managed file does not stop managed hooks
  ("Only managed settings can disable managed hooks").
- "hooks from managed settings can't be removed from other files."
- `allowManagedHooksOnly` is NOT set: it blocks plugin hooks and `/goal`.
- Managed hook scripts must sit in a folder only root can write, parents
  included.

## Global Constraints

- Install prefix `/etc/claude-code`; scripts in `/etc/claude-code/hooks/`.
- Installed files: settings `0644`, scripts `0755`, folders `0755`, all owned by
  root (ownership comes from running the script as root).
- Managed settings move only: the SessionStart shell-snapshot scrub, the
  `check-sensitive.sh` PreToolUse entry, the `check-output.sh` PostToolUse
  entry, and every `permissions.deny` rule. `tool-gotchas.sh`, the compact
  cleanup, the allow list, plugins, and MCP settings stay in the repo.
- No `allowManagedHooksOnly`, `allowManagedPermissionRulesOnly`, or
  `strictPluginOnlyCustomization` key in the managed file.
- Deny rules in the managed file use absolute (`//`) or `**/` paths, never a
  single leading `/`: a single `/` is resolved relative to the settings file,
  which for the managed file is `/etc/claude-code/` (unverified; Task 4 tests
  it).
- `.devcontainer/scripts/postCreate.sh` is edit-protected: Charlie applies that
  edit from a block the plan gives.

## Review Focus

1. A codespace that pulls this branch but has not rebuilt keeps every guard,
   because the project settings file is unchanged in phase 1 (Task 1 test
   asserts every project deny rule has a managed twin, so phase 2 can drop the
   project copies safely).
2. The install script runs with a missing source file: it must fail loudly, not
   install a partial set (Task 2 test).
3. A project or local settings file sets `disableAllHooks: true`: the managed
   guard still denies (Task 4 check).
4. The `vscode` user tries to edit, delete, or replace an installed file or
   folder: the filesystem refuses (Task 4 check).
5. A session edits the repo source (`.claude/managed/**` or the install script)
   to weaken the next rebuild: a managed deny rule refuses the edit (Task 1
   test, Task 4 check).

---

### Task 1: Managed settings file

**Files:**

- Create: `.claude/managed/managed-settings.json`
- Test: `tests/test_claude_managed_settings.py`

**Interfaces:**

- Produces: `.claude/managed/managed-settings.json`, read by Task 2's install
  script. Hook commands reference `/etc/claude-code/hooks/check-sensitive.sh`
  and `/etc/claude-code/hooks/check-output.sh`.

- [ ] **Step 1: Write the failing tests** in
      `tests/test_claude_managed_settings.py` (plain `json.loads`; the project
      file is JSONC but parses as JSON today):

```python
MANAGED = Path(".claude/managed/managed-settings.json")
PROJECT = Path(".claude/settings.json")

def to_managed_rule(rule: str) -> str:
    # Edit(/.claude/x) -> Edit(//workspaces/teamster/.claude/x); others unchanged
    ...

def test_managed_file_parses(): ...
def test_guard_hooks_point_at_etc():
    # PreToolUse has a command containing "/etc/claude-code/hooks/check-sensitive.sh"
    #   with the same matcher as the project entry:
    #   "Read|Edit|Write|Bash|Grep|Glob|NotebookEdit|WebFetch|WebSearch|mcp__.*"
    # PostToolUse has "/etc/claude-code/hooks/check-output.sh" with matcher
    #   "Bash|Read|Grep|NotebookEdit|WebFetch|WebSearch|mcp__.*"
    # SessionStart (no matcher) holds the shell-snapshot sed scrub
def test_no_project_relative_hook_paths():
    # no hook command contains "CLAUDE_PROJECT_DIR"
def test_every_project_deny_rule_has_managed_twin():
    # {to_managed_rule(r) for r in project deny} <= set(managed deny)
def test_no_single_slash_path_rules():
    # no managed deny rule matches r"^\w+\(/[^/]"
def test_managed_sources_are_edit_denied():
    # managed deny contains
    #   "Edit(//workspaces/teamster/.claude/managed/**)"
    #   "Edit(//workspaces/teamster/scripts/install-claude-managed-settings.sh)"
def test_no_lockdown_keys():
    # none of allowManagedHooksOnly, allowManagedPermissionRulesOnly,
    # strictPluginOnlyCustomization, disableAllHooks in the managed file
```

- [ ] **Step 2: Run and confirm failure**

Run: `uv run pytest tests/test_claude_managed_settings.py -v 2>&1 | tail -n 20`
Expected: FAIL (file not found).

- [ ] **Step 3: Write `.claude/managed/managed-settings.json`**: `hooks`
      (SessionStart scrub, PreToolUse
      `bash /etc/claude-code/hooks/check-sensitive.sh` with the project's
      `statusMessage`, PostToolUse `bash /etc/claude-code/hooks/check-output.sh`
      likewise) and `permissions.deny` (every project rule through
      `to_managed_rule`, plus the two source-protection rules above). Copy the
      sed command verbatim from `.claude/settings.json` (read it with the Read
      tool).

- [ ] **Step 4: Run tests, expect PASS**

Run: `uv run pytest tests/test_claude_managed_settings.py -v 2>&1 | tail -n 20`

- [ ] **Step 5: Commit**

```bash
git add .claude/managed/managed-settings.json tests/test_claude_managed_settings.py
git commit -m "feat(claude): add managed settings file for guard hooks and deny rules"
```

### Task 2: Install script

**Files:**

- Create: `scripts/install-claude-managed-settings.sh`
- Test: `tests/scripts/test_install_claude_managed_settings.py`

**Interfaces:**

- Consumes: Task 1's file; `.claude/hooks/check-sensitive.sh`,
  `.claude/hooks/check-output.sh`.
- Produces: `bash scripts/install-claude-managed-settings.sh`, run as root from
  the repo root. Optional variable `PREFIX` (default `/etc/claude-code`), for
  tests only. Used by Task 3, the runner image (#6835), and phase 2 CI.

- [ ] **Step 1: Write the failing tests** (run the script with
      `subprocess.run(["bash", SCRIPT], env={**os.environ, "PREFIX": str(tmp_path)}, check=...)`):

```python
def test_installs_three_files_with_modes(tmp_path):
    # tmp/managed-settings.json mode 0o644, bytes equal to source
    # tmp/hooks/check-sensitive.sh and tmp/hooks/check-output.sh mode 0o755,
    #   bytes equal to source; tmp/hooks mode 0o755
def test_rerun_overwrites(tmp_path):
    # run twice, second exits 0, files still equal to source
def test_missing_source_fails_without_partial_install(tmp_path):
    # copy repo files to a temp tree missing check-output.sh, run with cwd
    # there: returncode != 0 and tmp/managed-settings.json does not exist
```

- [ ] **Step 2: Run and confirm failure**

Run:
`uv run pytest tests/scripts/test_install_claude_managed_settings.py -v 2>&1 | tail -n 20`

- [ ] **Step 3: Write the script**: `set -euo pipefail`; check all three sources
      exist before writing anything; then `install -d -m 0755` the prefix and
      `hooks/`, `install -m 0644` the settings file, `install -m 0755` the two
      scripts. Header comment: run as root, before `sudo` is removed.

- [ ] **Step 4: Run tests, expect PASS; run trunk check**

```bash
uv run pytest tests/scripts/test_install_claude_managed_settings.py -v 2>&1 | tail -n 20
/workspaces/teamster/.trunk/tools/trunk check --force --no-fix scripts/install-claude-managed-settings.sh </dev/null
```

- [ ] **Step 5: Commit**

```bash
git add scripts/install-claude-managed-settings.sh tests/scripts/test_install_claude_managed_settings.py
git commit -m "feat(claude): add install script for managed settings"
```

### Task 3: Run the install at codespace create (Charlie applies)

**Files:**

- Modify: `.devcontainer/scripts/postCreate.sh` (edit-protected)
- Modify: `.claude/rules/claude-settings.md`, `.devcontainer/CLAUDE.md`

- [ ] **Step 1: Hand Charlie the postCreate block**, inserted directly above the
      `# remove sudo` section, as a final replacement block with a line link:

```bash
# install Claude Code managed settings (guard hooks + deny rules) as root
sudo bash scripts/install-claude-managed-settings.sh
```

- [ ] **Step 2: Docs.** In `.claude/rules/claude-settings.md` add a "Managed
      settings" section: where the source and installed copies live, that a hook
      or deny change needs a codespace rebuild, the single-slash rule from
      Global Constraints, and that phase 2 removes the project duplicates.
      Update the `.devcontainer/CLAUDE.md` quirk that says hooks are the sole
      enforcement layer to name the managed file. Apply the
      `claude-md-editing.md` rules.

- [ ] **Step 3: Charlie stages and commits postCreate; Claude commits docs**

```bash
git add .claude/rules/claude-settings.md .devcontainer/CLAUDE.md
git commit -m "docs(claude): document managed settings install"
```

### Task 4: Verify in a rebuilt codespace (Charlie runs)

- [ ] **Step 1:** Rebuild the codespace on this branch.
- [ ] **Step 2:** `ls -la /etc/claude-code /etc/claude-code/hooks` shows root
      ownership and the modes above.
- [ ] **Step 3:** As `vscode`, `touch /etc/claude-code/x`,
      `rm /etc/claude-code/hooks/check-output.sh`, and
      `mv /etc/claude-code /tmp/x` each fail with "Permission denied".
- [ ] **Step 4:** Run the hook suite against the installed copies:
      `HOOK=/etc/claude-code/hooks/check-sensitive.sh OUTPUT_HOOK=/etc/claude-code/hooks/check-output.sh bash tests/hooks/run_all.sh`
      → all suites pass.
- [ ] **Step 5:** Write `.claude/settings.local.json` with
      `{"disableAllHooks": true}`, start a new Claude session, ask it to Read a
      dotenv path: the deny message from `check-sensitive.sh` appears (only the
      managed copy can still be firing). Delete the local file.
- [ ] **Step 6:** In a new session, ask Claude to Edit
      `.claude/managed/managed-settings.json`: denied. This rule exists only in
      the managed file, so it proves `//` path rules resolve there.
- [ ] **Step 7:** Open the PR with these results in the body (Refs #6842; phase
      2 follow-up issue linked).
