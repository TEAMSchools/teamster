import shutil
import subprocess
from pathlib import Path

import pytest

# trunk-ignore(pyright/reportAttributeAccessIssue): conftest.py registers cube_validation
from cube_validation import local_main, pipeline


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    origin = tmp_path / "origin.git"
    subprocess.run(
        ["git", "init", "--bare", "-b", "main", str(origin)],
        check=True,
        capture_output=True,
    )
    clone = tmp_path / "clone"
    subprocess.run(
        ["git", "clone", str(origin), str(clone)], check=True, capture_output=True
    )
    _git(clone, "config", "user.email", "t@example.com")
    _git(clone, "config", "user.name", "t")
    _git(clone, "checkout", "-b", "main")
    cube = clone / "src/cube"
    (cube / "model/views").mkdir(parents=True)
    (cube / "cube.js").write_text("module.exports = {};")
    (cube / "package-lock.json").write_text('{"lockfileVersion": 3}')
    (cube / "model/views/v.yml").write_text("views: []")
    _git(clone, "add", "src/cube")
    _git(clone, "commit", "-m", "init")
    _git(clone, "push", "origin", "main")
    (cube / "node_modules").mkdir()
    (cube / "node_modules/.keep").write_text("")
    return clone


def test_main_source_reads_commit_and_tree(repo):
    s = local_main.main_source(repo)
    assert s.commit == _git(repo, "rev-parse", "origin/main")
    assert s.tree == _git(repo, "rev-parse", "origin/main:src/cube")


def test_main_source_refuses_when_fetch_fails(repo):
    _git(repo, "remote", "set-url", "origin", str(repo / "missing"))
    with pytest.raises(pipeline.Refusal, match="fetch"):
        local_main.main_source(repo)


def test_check_lockfile_refuses_a_lagging_lockfile(repo):
    (repo / "src/cube/package-lock.json").write_text('{"lockfileVersion": 0}')
    with pytest.raises(pipeline.Refusal, match="package-lock.json"):
        local_main.check_lockfile(repo)


def test_check_lockfile_passes_when_matching(repo):
    local_main.check_lockfile(repo)


def test_export_writes_main_tree_and_links_node_modules(repo, tmp_path):
    s = local_main.main_source(repo)
    d = local_main.export(repo, s, tmp_path / "cache")
    assert (d / "model/views/v.yml").is_file()
    assert (d / "node_modules").resolve() == (repo / "src/cube/node_modules").resolve()


def test_export_ignores_uncommitted_edits(repo, tmp_path):
    (repo / "src/cube/model/views/v.yml").write_text("dirty")
    d = local_main.export(repo, local_main.main_source(repo), tmp_path / "cache")
    assert (d / "model/views/v.yml").read_text() != "dirty"


def test_export_refuses_without_node_modules(repo, tmp_path):
    shutil.rmtree(repo / "src/cube/node_modules")
    with pytest.raises(pipeline.Refusal, match="npm ci"):
        local_main.export(repo, local_main.main_source(repo), tmp_path / "cache")


def test_source_json_round_trip():
    s = local_main.Source(commit="a", tree="b")
    assert local_main.Source.from_json(s.to_json()) == s
    assert local_main.Source.from_json(None) is None
