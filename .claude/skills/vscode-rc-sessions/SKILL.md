---
name: vscode-rc-sessions
description:
  'Use when sessions started with `claude rc` (Remote Control server mode) or
  driven from claude.ai or the Claude mobile app are missing from the VS Code
  extension''s Local or Cloud session list, a user wants a Remote Control
  session "in the panel", a `vscode://anthropic.claude-code/open?session=` link
  shows "Couldn''t open that session here, so this is a new one", or "Open
  Claude in Terminal" fails with "bash: claude: command not found".'
---

# Remote Control sessions in the VS Code panel

Sessions that the `claude rc` server starts are saved like any other session, in
`~/.claude/projects/-workspaces-teamster/<session-id>.jsonl`. They do not appear
in the panel because the server starts them through the SDK, so every line of
the file carries `"entrypoint":"sdk-cli"`. The extension skips any session whose
entrypoint is `sdk-cli`, `sdk-ts` or `sdk-py`, or whose `sessionKind` is
`daemon` or `daemon-worker` (function `ATe` in the extension's `extension.js`,
checked on 2.1.336). That hides them from the Local tab and makes the open link
start a new session instead. `claude --resume` and the Cloud tab do not fix
this.

The fix rewrites the marker to `cli`. The extension does not support this, so
confirm with the user before you edit their session files, and re-check `ATe` if
the extension version has changed.

## Steps

1. **Find the sessions.** List the SDK-started ones with their first prompt, so
   the user can match them to the names `claude rc` showed:

   ```bash
   cd ~/.claude/projects/-workspaces-teamster
   for f in $(grep -l '"entrypoint":"sdk-cli"' *.jsonl); do
     echo "== ${f%.jsonl}"
     jq -r 'select(.type=="user" and (.message.content|type=="string")) | .message.content' "$f" | head -n 1 | cut -c1-100
   done
   ```

   The names in the `claude rc` list come from claude.ai and are not in the
   files, so match by first prompt. If none turn up, the server may have run in
   `--spawn=worktree` mode or from another folder: run the same loop over every
   folder under `~/.claude/projects/`. A worktree session opens only in a VS
   Code window on that folder.

2. **Ask which to restore.** Show the list and ask the user which sessions to
   restore. Edit only those. A restored session can no longer be reached from
   claude.ai through Remote Control, so a session the user still drives from
   their phone stays as it is.

3. **Stop the server.** The user presses Ctrl+C in the `claude rc` terminal. It
   may still write to these files, and a session open in two places clashes.

4. **Rewrite the marker** for each chosen session, keeping a backup:

   ```bash
   cd ~/.claude/projects/-workspaces-teamster
   cp -p <id>.jsonl <id>.jsonl.bak
   sed -i 's/"entrypoint":"sdk-cli"/"entrypoint":"cli"/g' <id>.jsonl
   grep -c '"entrypoint":"sdk-cli"' <id>.jsonl   # expect 0
   jq -c . <id>.jsonl > /dev/null                # still valid JSON lines
   ```

5. **Open it in the panel** with the extension's link (its `/open` URI handler),
   written as a markdown link the user can click:
   `vscode://anthropic.claude-code/open?session=<id>`. If clicking does nothing,
   the user pastes it into their laptop browser's address bar.

6. **Rename.** The panel gives the session a new title when it opens. The user
   restores the `claude rc` name with **Rename Session Tab**. Do not write a
   title into the file while the session is open in the panel.

7. When the session opens, the user can delete the `.bak` files. After the edit,
   claude.ai no longer reaches the session through Remote Control. It is an
   ordinary session in this codespace. Sessions that `claude rc` starts later
   need the same edit.

## `claude: command not found`

The Codespace does not install the Claude CLI. The extension ships its own copy
under
`~/.vscode-remote/extensions/anthropic.claude-code-<version>-linux-x64/resources/native-binary/claude`.
A wrapper in `~/.local/bin` runs the newest copy, so it survives extension
updates:

```bash
cat > ~/.local/bin/claude <<'EOF'
#!/usr/bin/env bash
exec "$(ls -d ~/.vscode-remote/extensions/anthropic.claude-code-*/resources/native-binary/claude | sort -V | tail -n 1)" "$@"
EOF
chmod +x ~/.local/bin/claude
```

A terminal opened before the wrapper existed needs a new terminal. With the
wrapper in place, `claude upgrade` warns that the file was not created by the
native installer. That is expected: the extension updates its own copy, so skip
`claude upgrade`. Removing the wrapper and running `claude update` hands the
file back to the native installer, which may then run a different version than
the panel.

The wrapper lives in the home folder. A codespace rebuild may remove it.
