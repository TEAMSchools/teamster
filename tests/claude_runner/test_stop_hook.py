"""The runner's Stop hook nudges a session to commit and push before it idles out."""

import json
import os
import subprocess
from pathlib import Path

import pytest

RUNNER_DIR = Path(__file__).parents[2] / ".k8s/claude-runner/runner"
HOOK = RUNNER_DIR / "stop-hook-nudge.sh"
SETTINGS = RUNNER_DIR / "user-settings.json"
DOCKERFILE = (RUNNER_DIR / "Dockerfile").read_text()


def git(cwd, *args):
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path):
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "--bare", "-b", "main", str(origin))
    work = tmp_path / "work"
    git(tmp_path, "clone", str(origin), str(work))
    (work / "a.txt").write_text("a\n")
    git(work, "add", "a.txt")
    git(work, "commit", "-m", "first")
    git(work, "push", "origin", "HEAD:main")
    return work


def nudge(project_dir, payload='{"stop_hook_active":false}'):
    result = subprocess.run(
        ["sh", str(HOOK)],
        input=payload,
        capture_output=True,
        text=True,
        env={**os.environ, "CLAUDE_PROJECT_DIR": str(project_dir)},
    )
    assert result.returncode == 0
    return json.loads(result.stdout) if result.stdout else {}


def test_clean_pushed_checkout_stays_silent(repo):
    assert nudge(repo) == {}


def test_uncommitted_change_is_nudged(repo):
    (repo / "b.txt").write_text("b\n")
    out = nudge(repo)
    assert out["decision"] == "block"
    assert "uncommitted" in out["reason"]


def test_unpushed_commit_is_nudged(repo):
    (repo / "b.txt").write_text("b\n")
    git(repo, "add", "b.txt")
    git(repo, "commit", "-m", "second")
    out = nudge(repo)
    assert out["decision"] == "block"
    assert "1 unpushed commit" in out["reason"]


def test_nudges_once_per_turn(repo):
    (repo / "b.txt").write_text("b\n")
    assert nudge(repo, '{"stop_hook_active":true}') == {}


def test_not_a_repo_stays_silent(tmp_path):
    assert nudge(tmp_path) == {}


def test_claude_dir_is_not_work(repo):
    # the runner writes per-session state under the checkout's .claude/
    (repo / ".claude").mkdir()
    (repo / ".claude" / "state.json").write_text("{}\n")
    assert nudge(repo) == {}


def test_unpushed_commit_on_detached_head_is_nudged(repo):
    (repo / "b.txt").write_text("b\n")
    git(repo, "add", "b.txt")
    git(repo, "commit", "-m", "second")
    git(repo, "checkout", "--detach")
    assert "detached HEAD" in nudge(repo)["reason"]


def test_never_fetched_checkout_stays_silent(tmp_path):
    git(tmp_path, "init", "-b", "main")
    git(tmp_path, "remote", "add", "origin", "https://example.invalid/r.git")
    (tmp_path / "a.txt").write_text("a\n")
    git(tmp_path, "add", "a.txt")
    git(tmp_path, "commit", "-m", "first")
    assert nudge(tmp_path) == {}


def test_settings_run_the_hook_on_stop():
    (entry,) = json.loads(SETTINGS.read_text())["hooks"]["Stop"]
    (hook,) = entry["hooks"]
    assert hook["type"] == "command"
    assert hook["command"] == '"$CLAUDE_CONFIG_DIR/hooks/stop-hook-nudge.sh"'
    # git status on the full teamster checkout is slower than the docs' 10s
    assert hook["timeout"] >= 30


def test_image_seeds_both_into_the_runner_users_claude_dir():
    # the runner snapshots ~/.claude at startup and seeds it into every session
    assert (
        "COPY --chown=vscode:vscode .k8s/claude-runner/runner/user-settings.json "
        "/home/vscode/.claude/settings.json"
    ) in DOCKERFILE
    assert (
        "COPY --chown=vscode:vscode --chmod=0755 "
        ".k8s/claude-runner/runner/stop-hook-nudge.sh "
        "/home/vscode/.claude/hooks/stop-hook-nudge.sh"
    ) in DOCKERFILE
