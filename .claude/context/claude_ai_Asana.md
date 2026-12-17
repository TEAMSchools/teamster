# Asana MCP conventions

The "TEAMster" project is the canonical tracker for engineering work. Tasks are
named `#NNNN | title` (NNNN = GitHub issue or PR number) — parse to map Asana ↔
GitHub. The Type custom field tags each task `Issue`, `Pull Request`, or
`Ad Hoc`. The `asana-sync` workflow creates each `#NNNN |` task in TEAMster
Backlog, nests a PR task under the task of the issue it closes or `Refs` and
moves that issue's task to In progress, nests a GitHub sub-issue's task under
its parent issue's task, and completes a task and moves it to Ready when its
item closes. Completing fills a blank due date with the Eastern close date and a
blank assignee with the opener; it never overwrites a set value. An open task's
assignee is left alone, since a cleared assignee marks shared backlog. Reopening
clears the due date only when it equals the completion date. A weekly run
completes tasks whose item closed, nests unparented open sub-issue tasks
(Actions cannot trigger on a sub-issue link, so a link added after opening waits
for this run), and creates missing ones; GitHub state wins, so reopen the GitHub
item, not the task. A task moved by hand keeps its parent. cube-builder's
_Sweep_ places Cube build tasks. The workflow matches a task by its `#NNNN |`
prefix and the item's URL in its notes: keep both on `Issue` and `Pull Request`
tasks, and drop the prefix only on `Ad Hoc` tasks.

Issue task notes carry only the issue link and author. Before judging whether a
task can proceed, read the GitHub issue's comments and the task's `Approval:` or
`Decide` subtasks. Those subtasks belong to no project, so a project listing
misses them; find them with `search_tasks(text: "Approval", is_subtask: true)`
or the parent's subtasks.

- Approval subtasks take plain `notes` (lines separated by newlines), not
  `html_notes`; read `notes` and the subtask's `permalink_url` back with
  `opt_fields` `approval_status,notes,permalink_url`.
- `create_tasks` `html_notes` only accepts this tag allowlist: `body`, `strong`,
  `em`, `u`, `s`, `code`, `ol`, `ul`, `li`, `a`, `blockquote`, `pre`, `h1`,
  `h2`, `hr/`, `img`. `<p>` and `<br>` are rejected with "XML is invalid" —
  structure content with headings + lists, no paragraph tags.
- `create_tasks.custom_fields` is a JSON-encoded string, not a nested object:
  `"{\"<field_gid>\":\"<option_gid>\"}"`.
- `search_tasks` rejects this workspace's custom-field GIDs
  (`Not a valid search parameter`). Paginate with `get_tasks` and filter
  client-side.
- `get_tasks.completed_since` requires a full ISO 8601 datetime. Pass a
  far-future date (`"2030-01-01T00:00:00Z"`) to list only incomplete tasks.
- Approval tasks are `create_tasks` with `resource_subtype: approval`.
  `approval_status` is `pending | approved | rejected | changes_requested`, set
  through `update_tasks`. Approve, reject and request changes all mark the task
  completed: read `approval_status`, never `completed`.
- `update_tasks` supports `parent` for re-parenting; `null` flattens.
- Pagination cursors return as `next_page.offset` — pass to `get_tasks.offset`
  until null. Paginate in the main loop: `check-output.sh` redacts the offset in
  a subagent's result, so a subagent only ever gets page 1.
- **VS Code extension swallows `create_task_preview*` widgets.** Use
  `create_tasks` directly.
- Resolve GitHub-login → Asana email via
  `search_objects(resource_type: "user")`. Workspace spans three email domains
  (`teamschools.org`, `kippteamandfamily.org`, `kippnj.org`).
