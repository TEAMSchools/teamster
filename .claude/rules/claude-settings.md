---
paths:
  - ".claude/settings.json"
  - ".claude/settings.local.json"
  - ".claude/hooks/**"
  - ".devcontainer/scripts/**"
  - ".claude/context/**"
  - ".claude/managed/**"
  - "scripts/install-claude-managed-settings.sh"
---

# Editing hooks and settings

Loads on the first read of a hook script, a settings file, a devcontainer
script, a `.claude/context/` file, or the managed settings source. Hook block
list: `.claude/CLAUDE.md`.

## Managed settings

The guard hooks (`check-sensitive.sh`, `check-output.sh`), the shell-snapshot
scrub, and every `permissions.deny` rule also live in
`.claude/managed/managed-settings.json`. `postCreate.sh` runs
`scripts/install-claude-managed-settings.sh` as root, which copies that file to
`/etc/claude-code/managed-settings.json` and the two guard scripts to
`/etc/claude-code/hooks/`. Root ownership means no session can edit or remove
them, and no other settings file can override or remove a managed hook or deny
rule.

- A change to a guard hook, the managed file, or a deny rule reaches a codespace
  only after a rebuild. Edit the hook in `.claude/hooks/` (source of truth) and
  run the hook suite against it as usual.
- `tests/test_claude_managed_settings.py` fails when a project deny rule has no
  managed twin. Add a new deny rule to both files until `.claude/settings.json`
  drops its copies (#6842 phase 2).
- In the managed file, path rules are absolute (`//workspaces/teamster/...`) or
  `**/`. A single leading `/` resolves against the settings file's own folder,
  `/etc/claude-code/`, not the checkout.
- Do not set `allowManagedHooksOnly`: it blocks plugin hooks and `/goal`.
- Everything the next rebuild runs or installs as root (`.claude/managed/**`,
  the install script, `.claude/hooks/**/*.sh`, `.devcontainer/scripts/`) is
  Edit-denied in every checkout, worktrees included (`**/` rules), and blocked
  from Bash by `check-sensitive.sh` Rules 1d and 2. PR review on `main` remains
  the control on what ships.

## Modifying protected files

- Hook scripts (`.claude/hooks/**/*.sh`), `.devcontainer/scripts/`,
  `.claude/managed/**`, `scripts/install-claude-managed-settings.sh`, and
  `.claude/settings.json` / `.claude/settings.local.json`: draft changes,
  present to user for manual application using complete code blocks — show only
  the final replacement block, never an old+new pair (which reads like a diff
  and invites copy errors) — with a file + line number link, ordered
  top-to-bottom, commentary separate from the edits. When the change belongs on
  a worktree branch, link the worktree copy
  (`.claude/worktrees/<branch>/<path>`): a link to the main-checkout path opens
  the file the branch never sees
- Those files must also be staged and committed manually
- Commit message blocked by the hook: `.claude/CLAUDE.md` _Protected files_.

## permissions.deny vs hooks

`Bash(<pattern>)` deny rules match from the **start** of the command only. Hooks
scan the full command string. For `op`, both are needed — do not remove one in
favor of the other.

## permissions.deny path prefixes

Rules for project-root paths use `/` (e.g. `Edit(/.claude/hooks/**/*.sh)`).
Rules for home-dir paths must use `~` (e.g.
`Edit(~/.claude/shell-snapshots/**)`). Using `/` for a home-dir path silently
fails — the rule never matches.

Glob depth: `Edit(/.claude/skills/**)` may not match deeply nested paths. When
an approval prompt appears despite an apparently-covering rule, accept it — the
dialog auto-adds a narrower per-subdirectory rule that works.

## Settings file integrity

Hooks and `permissions.deny` rules are defined in `.claude/settings.json`
(JSONC). If the parser rejects the file, **all settings are silently ignored** —
no hooks fire, no deny rules apply. Claude Code does not log a warning.

- Keep `settings.json` as clean JSONC — avoid large commented-out blocks
- Validate after edits: the file must parse as valid JSONC
- Symptoms of a broken file: hooks stop firing, deny rules stop blocking, no
  error messages
- Recovery: validate by running `bash tests/hooks/run_all.sh` (denials should
  pass); if hooks still don't fire, restore `.claude/settings.json` from git.
  Hooks resume on the next tool call after fix.

## Regression tests and hook editing

See `.claude/hooks/CLAUDE.md` (loads when working under `.claude/hooks/`):
`bash tests/hooks/run_all.sh`, ad-hoc rule probing via a scratch harness, and
the recurring gotchas when editing the hooks (phantom CI revert, `SC2312`).

## Hook protocol

Claude Code hooks communicate decisions via **stdout JSON + exit code 0**:

- **Allow**: exit 0 with no output (or empty stdout)
- **PreToolUse deny**: exit 0 with
  `{"hookSpecificOutput": {"permissionDecision": "deny", ...}}` on stdout
- **PostToolUse redact**: exit 0 with
  `{"hookSpecificOutput": {"updatedToolOutput": <redacted tool_response>, ...}}`.
  PostToolUse cannot deny: the tool already ran, and `permissionDecision` is
  silently ignored on this event. `updatedToolOutput` must keep the tool's
  output shape or the harness drops it and shows the original.
  `{"decision": "block", "reason": ...}` ends the turn with a warning and is
  used only when there is nothing to redact.

**Exit 1 is a non-blocking error** — Claude Code logs it but executes the tool
anyway. Never use `exit 1` to deny. Never write deny JSON to stderr (`>&2`). The
regression test suite (`expect_deny_exit0`) enforces both invariants.

A hook command runs from the session's current directory, so a script that
cannot be found exits 127, which is also a non-blocking error: every tool call
then runs with no guard. Start each hook command path with
`"$CLAUDE_PROJECT_DIR"/`, never a relative `.claude/hooks/...`. Paths the script
itself reads or writes need the same anchor: `cd` to
`"${CLAUDE_PROJECT_DIR:-.}"` at the top, or the script silently finds nothing.

Auto mode does not replace either hook: `permissions.deny` and PreToolUse hooks
run before the classifier, and the classifier never sees tool results.

## Context injection (`tool-gotchas.sh`)

A third hook adds context instead of blocking. `tool-gotchas.sh` (PreToolUse,
matcher `Agent|Workflow|mcp__.*`) injects `.claude/context/<key>.md` the first
time a key is used in a session. The key is the server segment of an MCP tool
name (`mcp__<server>__<tool>`), or `agent` for the `Agent` and `Workflow` tools.
Add or change guidance for a server by editing that file — no hook or settings
change needed. A new non-MCP tool needs a new `case` arm in the script.

A claude.ai connector is `claude_ai_<name>` in a codespace and plain `<name>` in
a cloud session. `<name>.md` is a symlink to `claude_ai_<name>.md`, so edit the
target and add both when you add a connector. Permission rules match the literal
tool name, so they also need both forms.

- It fails **open** (unparseable payload → exit 0, call proceeds) because it
  only adds context. The two guard hooks fail closed on a bad payload — do not
  copy this pattern into them.
- `additionalContext` is consumed by PreToolUse at runtime but is NOT in the
  harness's documented PreToolUse schema (only `permissionDecision`,
  `permissionDecisionReason`, `updatedInput` are). If injection silently stops
  after an upgrade, move the matcher to PostToolUse, where the field IS
  documented; the script echoes the event name back, so it needs no edit.
- Fires once per session per server, tracked by
  `.claude/scratch/.gotchas-<session>-<server>`. A SessionStart `compact` hook
  deletes those markers so the guidance survives a compaction.
