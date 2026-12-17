"""Offline tests for the runner's --exec-path wrapper."""

import os
import stat
import subprocess
from pathlib import Path

import pytest

WRAPPER = Path(__file__).parents[2] / ".k8s/claude-runner/runner/session-wrapper.sh"

FAKE_CLAUDE = """#!/bin/bash
echo "args:$*"
echo "stdin:$(cat)"
exit 7
"""


@pytest.fixture
def sandbox(tmp_path):
    repo = tmp_path / "repo"
    pkgs = tmp_path / "pkgs"
    (repo / "src/dbt/kipptaf").mkdir(parents=True)
    (pkgs / "kipptaf").mkdir(parents=True)
    fake = tmp_path / "claude"
    fake.write_text(FAKE_CLAUDE)
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    return repo, pkgs, fake


def run(sandbox, args=(), stdin=""):
    repo, pkgs, fake = sandbox
    return subprocess.run(
        ["bash", str(WRAPPER), *args],
        input=stdin,
        capture_output=True,
        text=True,
        env={
            "PATH": os.environ["PATH"],
            "TEAMSTER_REPO_DIR": str(repo),
            "DBT_PACKAGES_DIR": str(pkgs),
            "CLAUDE_RUNNER_CLAUDE_BIN": str(fake),
        },
    )


def test_links_baked_packages_into_each_project(sandbox):
    repo, pkgs, _ = sandbox
    run(sandbox)
    link = repo / "src/dbt/kipptaf/dbt_packages"
    assert link.is_symlink()
    assert link.resolve() == (pkgs / "kipptaf").resolve()


def test_leaves_an_existing_dbt_packages_alone(sandbox):
    repo, _, _ = sandbox
    existing = repo / "src/dbt/kipptaf/dbt_packages"
    existing.mkdir()
    (existing / "keep").write_text("x")
    run(sandbox)
    assert not existing.is_symlink()
    assert (existing / "keep").exists()


def test_skips_a_project_the_checkout_lacks(sandbox):
    repo, pkgs, _ = sandbox
    (pkgs / "ghost").mkdir()
    result = run(sandbox)
    assert not (repo / "src/dbt/ghost").exists()
    assert result.returncode == 7


def test_passes_args_stdin_and_exit_code_through(sandbox):
    result = run(sandbox, args=["a b"], stdin="ping")
    assert "args:a b" in result.stdout
    assert "stdin:ping" in result.stdout
    assert result.returncode == 7


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory modes")
def test_starts_the_session_when_linking_fails(sandbox):
    repo, _, _ = sandbox
    project = repo / "src/dbt/kipptaf"
    project.chmod(0o555)
    try:
        result = run(sandbox, args=["go"], stdin="ping")
    finally:
        project.chmod(0o755)
    assert "args:go" in result.stdout
    assert result.returncode == 7
    assert "warning" in result.stderr.lower()


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def test_hides_the_link_from_git_status_and_adds_the_exclude_once(sandbox):
    repo, _, _ = sandbox
    git(repo, "init", "-q")
    (repo / ".gitignore").write_text("dbt_packages/\n")
    (repo / "src/dbt/kipptaf/dbt_project.yml").write_text("name: x\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "init")

    run(sandbox)
    run(sandbox)

    assert (repo / "src/dbt/kipptaf/dbt_packages").is_symlink()
    assert "dbt_packages" not in git(repo, "status", "--porcelain")
    exclude = (repo / ".git/info/exclude").read_text().splitlines()
    assert exclude.count("dbt_packages") == 1
