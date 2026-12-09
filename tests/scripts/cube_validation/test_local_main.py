import shutil
import socket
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


def test_main_source_refuses_when_main_has_no_cube_dir(repo):
    _git(repo, "rm", "-r", "-q", "src/cube")
    _git(repo, "commit", "-m", "drop cube")
    _git(repo, "push", "origin", "main")
    with pytest.raises(pipeline.Refusal, match="origin/main:src/cube"):
        local_main.main_source(repo)


def test_check_lockfile_refuses_without_a_lockfile(repo):
    (repo / "src/cube/package-lock.json").unlink()
    with pytest.raises(pipeline.Refusal, match="package-lock.json"):
        local_main.check_lockfile(repo)


def test_export_refuses_a_commit_git_cannot_archive(repo, tmp_path):
    bogus = local_main.Source(commit="f" * 40, tree="e" * 40)
    with pytest.raises(pipeline.Refusal, match="git archive"):
        local_main.export(repo, bogus, tmp_path / "cache")
    assert not (tmp_path / "cache" / "local-main" / bogus.tree).exists()


def test_a_missing_git_refuses(repo, monkeypatch):
    def no_git(*args, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", "git")

    monkeypatch.setattr(local_main.subprocess, "run", no_git)
    with pytest.raises(pipeline.Refusal, match="git"):
        local_main.main_source(repo, fetch=False)


def test_a_git_refusal_is_one_line(repo):
    _git(repo, "rm", "-r", "-q", "src/cube")
    _git(repo, "commit", "-m", "drop cube")
    _git(repo, "push", "origin", "main")
    with pytest.raises(pipeline.Refusal) as caught:
        local_main.main_source(repo)
    assert "\n" not in str(caught.value)


class FakePopen:
    """Stands in for `subprocess.Popen`; records the call and writes the log."""

    def __init__(self, lines, returncode=None):
        self.lines = lines
        self.returncode = returncode
        self.pid = 424242

    def __call__(self, args, *, cwd, env, stdout, stderr, start_new_session):
        self.args, self.cwd, self.env = args, cwd, env
        self.start_new_session = start_new_session
        for line in self.lines:
            stdout.write(line.format(port=env["PORT"]) + "\n")
        stdout.flush()
        return self

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode


@pytest.fixture
def source():
    return local_main.Source(commit="c" * 40, tree="t" * 40)


@pytest.fixture(autouse=True)
def killed(monkeypatch):
    """Never signal a real process group from a unit test."""
    calls = []
    monkeypatch.setattr(local_main.os, "killpg", lambda pgid, sig: calls.append(pgid))
    return calls


def test_serve_starts_with_settings_and_yields_url(tmp_path, source):
    fake = FakePopen(lines=["Cube API server (1.8.37) is listening on {port}"])
    with local_main.serve(tmp_path, source, popen=fake) as cube:
        assert cube.url == f"http://localhost:{fake.env['PORT']}/cubejs-api/v1"
        assert fake.env["CUBEJS_API_SECRET"] == cube.secret and len(cube.secret) == 64
        assert fake.env["CUBEJS_DB_TYPE"] == "bigquery"
        assert fake.env["CUBEJS_DB_BQ_PROJECT_ID"] == "teamster-332318"
        assert fake.env["NODE_ENV"] == "production"
        assert fake.env["CUBEJS_DEV_MODE"] == "false"
        assert fake.env["CUBEJS_REFRESH_WORKER"] == "false"
        assert fake.env["CUBEJS_CACHE_AND_QUEUE_DRIVER"] == "memory"
        assert "CUBEJS_PG_SQL_PORT" not in fake.env
        assert fake.args == ["npx", "cubejs-server"]
        assert fake.cwd == tmp_path
        assert fake.start_new_session is True
        assert cube.source == source


def test_serve_picks_free_ports(tmp_path, source):
    held = socket.socket()
    held.bind(("127.0.0.1", 0))
    held.listen()
    fake = FakePopen(lines=["is listening on {port}"])
    with local_main.serve(tmp_path, source, popen=fake):
        assert int(fake.env["PORT"]) != held.getsockname()[1]
        # production mode with no Cube Store installed spawns none
        assert not [k for k in fake.env if k.startswith("CUBESTORE")]
    held.close()


def test_serve_stops_group_when_body_raises(tmp_path, source, killed):
    fake = FakePopen(lines=["is listening on {port}"])
    with pytest.raises(RuntimeError):
        with local_main.serve(tmp_path, source, popen=fake):
            raise RuntimeError
    assert killed == [fake.pid]


def test_serve_refuses_with_log_tail_on_timeout(tmp_path, source, killed):
    fake = FakePopen(lines=["Error: cannot connect"])
    with pytest.raises(pipeline.Refusal, match="cannot connect"):
        with local_main.serve(tmp_path, source, popen=fake, timeout_s=0.2, poll_s=0.05):
            pass
    assert killed == [fake.pid]


def test_serve_refuses_when_server_exits_early(tmp_path, source):
    fake = FakePopen(lines=["boom"], returncode=1)
    with pytest.raises(pipeline.Refusal, match="exited"):
        with local_main.serve(tmp_path, source, popen=fake, timeout_s=5):
            pass
