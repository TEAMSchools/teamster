"""Checks the managed settings file against the project settings file.

The managed file is installed root-owned into /etc/claude-code by
scripts/install-claude-managed-settings.sh, so its guard hooks and deny rules
cannot be edited or removed from a session.
"""

import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MANAGED = REPO / ".claude/managed/managed-settings.json"
PROJECT = REPO / ".claude/settings.json"
CHECKOUT = "//workspaces/teamster"

SENSITIVE_MATCHER = (
    "Read|Edit|Write|Bash|Grep|Glob|NotebookEdit|WebFetch|WebSearch|mcp__.*"
)
OUTPUT_MATCHER = "Bash|Read|Grep|NotebookEdit|WebFetch|WebSearch|mcp__.*"


def _load(path: Path) -> dict:
    return json.loads(path.read_text())


def to_managed_rule(rule: str) -> str:
    """Rewrite a project-root rule (`Tool(/x)`) to an absolute one.

    A single leading slash resolves against the settings file's own folder,
    which for the managed file is /etc/claude-code, not the checkout.
    """
    match = re.fullmatch(r"(\w+)\(/([^/].*)\)", rule)
    if match is None:
        return rule
    tool, rest = match.groups()
    return f"{tool}({CHECKOUT}/{rest})"


def _commands(settings: dict, event: str) -> list[tuple[str | None, str]]:
    return [
        (entry.get("matcher"), hook["command"])
        for entry in settings["hooks"].get(event, [])
        for hook in entry["hooks"]
    ]


def test_to_managed_rule() -> None:
    assert to_managed_rule("Edit(/.claude/settings.json)") == (
        "Edit(//workspaces/teamster/.claude/settings.json)"
    )
    assert to_managed_rule("Read(//proc/**)") == "Read(//proc/**)"
    assert to_managed_rule("Read(**/.env)") == "Read(**/.env)"
    assert to_managed_rule("Bash(op *)") == "Bash(op *)"


def test_managed_file_parses() -> None:
    assert isinstance(_load(MANAGED), dict)


def test_guard_hooks_point_at_etc() -> None:
    managed = _load(MANAGED)
    assert (
        SENSITIVE_MATCHER,
        "bash /etc/claude-code/hooks/check-sensitive.sh",
    ) in _commands(managed, "PreToolUse")
    assert (
        OUTPUT_MATCHER,
        "bash /etc/claude-code/hooks/check-output.sh",
    ) in _commands(managed, "PostToolUse")

    project_scrub = [
        cmd
        for matcher, cmd in _commands(_load(PROJECT), "SessionStart")
        if matcher is None
    ]
    assert len(project_scrub) == 1
    assert (None, project_scrub[0]) in _commands(managed, "SessionStart")


def test_no_project_relative_hook_paths() -> None:
    managed = _load(MANAGED)
    for event in managed["hooks"]:
        for _, cmd in _commands(managed, event):
            assert "CLAUDE_PROJECT_DIR" not in cmd


def test_every_project_deny_rule_has_managed_twin() -> None:
    project_deny = _load(PROJECT)["permissions"]["deny"]
    managed_deny = set(_load(MANAGED)["permissions"]["deny"])
    missing = {to_managed_rule(r) for r in project_deny} - managed_deny
    assert not missing


def test_no_single_slash_path_rules() -> None:
    bad = [
        r for r in _load(MANAGED)["permissions"]["deny"] if re.match(r"^\w+\(/[^/]", r)
    ]
    assert not bad


def test_managed_sources_are_edit_denied() -> None:
    deny = _load(MANAGED)["permissions"]["deny"]
    # `**/` also covers worktree copies, which are what branches commit
    assert "Edit(**/.claude/managed/**)" in deny
    assert "Edit(**/scripts/install-claude-managed-settings.sh)" in deny
    # installed as root (hooks) or run with sudo (postCreate)
    assert "Edit(**/.claude/hooks/**/*.sh)" in deny
    assert "Edit(**/.devcontainer/scripts/**)" in deny


def test_no_lockdown_keys() -> None:
    managed = _load(MANAGED)
    for key in (
        "allowManagedHooksOnly",
        "allowManagedPermissionRulesOnly",
        "strictPluginOnlyCustomization",
        "disableAllHooks",
    ):
        assert key not in managed
