import importlib.util
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

# trunk-ignore(pyright/reportAttributeAccessIssue): conftest.py registers cube_validation
from cube_validation import local_main, pipeline

SERVER = "node_modules/@cubejs-backend/server"
DRIVER = "node_modules/@cubejs-backend/bigquery-driver"
LOCK = {
    "lockfileVersion": 3,
    "packages": {
        "": {
            "dependencies": {
                "@cubejs-backend/bigquery-driver": "^1.8.37",
                "@cubejs-backend/server": "^1.8.37",
            }
        },
        SERVER: {"version": "1.8.37"},
        DRIVER: {"version": "1.8.37"},
    },
}


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _installed(repo: Path, lock: dict) -> None:
    """Write npm's record of what `npm ci` installed from `lock`."""
    packages = {k: v for k, v in lock["packages"].items() if k}
    (repo / "src/cube/node_modules/.package-lock.json").write_text(
        json.dumps({"lockfileVersion": 3, "packages": packages})
    )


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
    (cube / "package-lock.json").write_text(json.dumps(LOCK))
    (cube / "model/views/v.yml").write_text("views: []")
    _git(clone, "add", "src/cube")
    _git(clone, "commit", "-m", "init")
    _git(clone, "push", "origin", "main")
    (cube / "node_modules").mkdir()
    (cube / "node_modules/.keep").write_text("")
    _installed(clone, LOCK)
    return clone


def test_main_source_reads_commit_and_tree(repo):
    s = local_main.main_source(repo)
    assert s.commit == _git(repo, "rev-parse", "origin/main")
    assert s.tree == local_main.served_tree(repo, s.commit)
    assert len(s.tree) == 40


def _pushed(repo: Path, path: str, text: str) -> None:
    file = repo / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)
    _git(repo, "add", path)
    _git(repo, "commit", "-qm", f"edit {path}")
    _git(repo, "push", "-q", "origin", "main")


@pytest.mark.parametrize(
    "path",
    [
        "src/cube/validation/attendance.yml",
        "src/cube/validation/verdicts/attendance.json",
        "src/cube/mcp/server.py",
        "src/cube/tests/c.test.js",
        "src/cube/q.live.js",
        "src/cube/README.md",
        "docs/elsewhere.md",
    ],
)
def test_a_file_the_server_never_reads_keeps_the_fingerprint(repo, path):
    before = local_main.main_source(repo)
    _pushed(repo, path, "changed")
    after = local_main.main_source(repo)
    assert after.commit != before.commit
    assert after.tree == before.tree


@pytest.mark.parametrize(
    "path",
    [
        "src/cube/model/views/v.yml",
        "src/cube/cube.js",
        "src/cube/foo.js",
        "src/cube/package-lock.json",
        "src/cube/model/cubes/new.yml",
        # Every file under model/ counts, whatever its name: Cube compiles its
        # .js, .yml, .yaml, .jinja and .py files, and the rest fail closed.
        "src/cube/model/x.test.js",
        "src/cube/model/cubes/q.live.js",
        "src/cube/model/views/NOTES.md",
    ],
)
def test_a_file_the_server_may_read_moves_the_fingerprint(repo, path):
    before = local_main.main_source(repo)
    _pushed(repo, path, "changed")
    assert local_main.main_source(repo).tree != before.tree


def test_the_fingerprint_is_the_asana_syncs(repo, monkeypatch):
    script = Path(__file__).resolve().parents[3] / "scripts" / "asana_sync.py"
    spec = importlib.util.spec_from_file_location("asana_sync_fingerprint", script)
    assert spec is not None and spec.loader is not None
    asana = importlib.util.module_from_spec(spec)
    sys.modules["asana_sync_fingerprint"] = asana
    spec.loader.exec_module(asana)
    assert asana.UNSERVED_DIRS == local_main.UNSERVED_DIRS
    assert asana.UNSERVED_NAMES == local_main.UNSERVED_NAMES
    assert asana.MODEL_DIR == local_main.MODEL_DIR
    _pushed(repo, "src/cube/validation/v.yml", "not served")
    _pushed(repo, "src/cube/mcp/README.md", "not served")
    _pushed(repo, "src/cube/model/x.test.js", "served")
    monkeypatch.setattr(asana, "REPO", str(repo))
    assert asana.main_cube_tree() == local_main.main_source(repo).tree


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


def test_check_lockfile_refuses_node_modules_installed_from_another_lockfile(repo):
    older = json.loads(json.dumps(LOCK))
    older["packages"][SERVER]["version"] = "1.8.36"
    _installed(repo, older)
    with pytest.raises(pipeline.Refusal, match="npm ci") as caught:
        local_main.check_lockfile(repo)
    assert "@cubejs-backend/server" in str(caught.value)


def test_check_lockfile_refuses_a_direct_dependency_installed_at_another_version(
    repo,
):
    older = json.loads(json.dumps(LOCK))
    older["packages"][DRIVER]["version"] = "1.8.36"
    _installed(repo, older)
    with pytest.raises(pipeline.Refusal, match="bigquery-driver"):
        local_main.check_lockfile(repo)


def test_check_lockfile_refuses_without_npms_install_record(repo):
    (repo / "src/cube/node_modules/.package-lock.json").unlink()
    with pytest.raises(pipeline.Refusal, match="npm ci"):
        local_main.check_lockfile(repo)


def test_check_lockfile_refuses_a_lockfile_pinning_no_server(repo):
    lock = {"lockfileVersion": 3, "packages": {"": {}}}
    (repo / "src/cube/package-lock.json").write_text(json.dumps(lock))
    _git(repo, "commit", "-qam", "no server")
    _git(repo, "push", "-q", "origin", "main")
    with pytest.raises(pipeline.Refusal, match="pins no @cubejs-backend/server"):
        local_main.check_lockfile(repo)


def test_export_writes_main_tree_and_links_node_modules(repo, tmp_path):
    s = local_main.main_source(repo)
    with local_main.export(repo, s, tmp_path / "cache") as d:
        assert (d / "model/views/v.yml").is_file()
        modules = (repo / "src/cube/node_modules").resolve()
        assert (d / "node_modules").resolve() == modules


def test_export_is_removed_after_the_block_leaving_node_modules(repo, tmp_path):
    s = local_main.main_source(repo)
    with local_main.export(repo, s, tmp_path / "cache") as d:
        pass
    assert not d.exists()
    assert (repo / "src/cube/node_modules/.keep").is_file()


def test_export_is_fresh_for_every_command(repo, tmp_path):
    s = local_main.main_source(repo)
    with local_main.export(repo, s, tmp_path / "cache") as first:
        (first / "model/views/v.yml").write_text("edited in the cache")
        with local_main.export(repo, s, tmp_path / "cache") as second:
            assert second != first
            assert (second / "model/views/v.yml").read_text() == "views: []"


def test_export_ignores_uncommitted_edits(repo, tmp_path):
    (repo / "src/cube/model/views/v.yml").write_text("dirty")
    s = local_main.main_source(repo)
    with local_main.export(repo, s, tmp_path / "cache") as d:
        assert (d / "model/views/v.yml").read_text() != "dirty"


def test_export_refuses_without_node_modules(repo, tmp_path):
    shutil.rmtree(repo / "src/cube/node_modules")
    s = local_main.main_source(repo)
    with pytest.raises(pipeline.Refusal, match="npm ci"):
        with local_main.export(repo, s, tmp_path / "cache"):
            pass


def _aged(path: Path, days: float) -> Path:
    stamp = time.time() - days * 86400
    os.utime(path, (stamp, stamp), follow_symlinks=False)
    return path


def test_export_sweeps_leftovers_older_than_a_day(repo, tmp_path):
    parent = tmp_path / "cache" / "local-main"
    parent.mkdir(parents=True)
    tree = "a" * 40

    def left(name: str, days: float, folder: bool) -> Path:
        path = parent / name
        if folder:
            path.mkdir()
            # As a stopped export left it: the link is removed, never followed.
            (path / "node_modules").symlink_to(repo / "src/cube/node_modules")
        else:
            path.write_text("log")
        return _aged(path, days)

    old_export = left(f"{tree[:12]}-x1", 2, True)
    old_log = left(f"{tree}-4123.log", 2, False)
    # Another session may be using these.
    new_export = left(f"{tree[:12]}-x2", 0.5, True)
    new_log = left(f"{tree}-4124.log", 0.5, False)
    # Not the validator's: never swept, however old.
    other = left("notes.txt", 5, False)

    s = local_main.main_source(repo)
    with local_main.export(repo, s, tmp_path / "cache"):
        pass

    assert not old_export.exists() and not old_log.exists()
    assert new_export.is_dir() and new_log.is_file() and other.is_file()
    assert (repo / "src/cube/node_modules/.keep").is_file()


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
        with local_main.export(repo, bogus, tmp_path / "cache"):
            pass
    assert not list((tmp_path / "cache" / "local-main").iterdir())


def test_a_missing_git_refuses(repo, monkeypatch):
    def no_git(*args, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", "git")

    monkeypatch.setattr(local_main.subprocess, "run", no_git)
    with pytest.raises(pipeline.Refusal, match="git"):
        local_main.main_source(repo)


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

    def __call__(self, args, *, cwd, env, stdout, stderr, preexec_fn):
        self.args, self.cwd, self.env = args, cwd, env
        self.preexec_fn = preexec_fn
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


@pytest.fixture
def export_dir(tmp_path):
    """An export whose borrowed `node_modules` holds the server's bin."""
    d = tmp_path / "export"
    server = d / local_main.SERVER_BIN
    server.parent.mkdir(parents=True)
    server.write_text("#!/bin/sh\n")
    return d


@pytest.fixture(autouse=True)
def killed(monkeypatch):
    """Never signal a real process group from a unit test."""
    calls = []
    monkeypatch.setattr(local_main.os, "killpg", lambda pgid, sig: calls.append(pgid))
    return calls


HANDLED = (signal.SIGTERM, signal.SIGHUP)


def _handlers():
    return {s: signal.getsignal(s) for s in HANDLED}


def test_serve_starts_with_settings_and_yields_url(export_dir, source):
    fake = FakePopen(lines=["Cube API server (1.8.37) is listening on {port}"])
    with local_main.serve(export_dir, source, popen=fake) as cube:
        assert cube.url == f"http://localhost:{fake.env['PORT']}/cubejs-api/v1"
        assert fake.env["CUBEJS_API_SECRET"] == cube.secret and len(cube.secret) == 64
        assert fake.env["CUBEJS_DB_TYPE"] == "bigquery"
        assert fake.env["CUBEJS_DB_BQ_PROJECT_ID"] == "teamster-332318"
        assert fake.env["NODE_ENV"] == "production"
        assert fake.env["CUBEJS_DEV_MODE"] == "false"
        assert fake.env["CUBEJS_REFRESH_WORKER"] == "false"
        assert fake.env["CUBEJS_CACHE_AND_QUEUE_DRIVER"] == "memory"
        assert "CUBEJS_PG_SQL_PORT" not in fake.env
        assert fake.cwd == export_dir
        assert callable(fake.preexec_fn)
        assert cube.source == source


def test_serve_execs_the_exports_own_server_never_npx(export_dir, source):
    fake = FakePopen(lines=["is listening on {port}"])
    with local_main.serve(export_dir, source, popen=fake):
        assert fake.args == [str(export_dir / "node_modules/.bin/cubejs-server")]
        assert "npx" not in " ".join(fake.args)


def test_serve_refuses_naming_npm_ci_without_the_server_bin(tmp_path, source):
    fake = FakePopen(lines=["is listening on {port}"])
    with pytest.raises(pipeline.Refusal, match="npm ci") as caught:
        with local_main.serve(tmp_path / "export", source, popen=fake):
            pass
    assert "\n" not in str(caught.value)
    assert not hasattr(fake, "args")


def test_serve_drops_inherited_cube_settings(export_dir, source, monkeypatch):
    monkeypatch.setenv("CUBEJS_SCHEMA_PATH", "/elsewhere/model")
    monkeypatch.setenv("CUBEJS_PG_SQL_PORT", "15432")
    monkeypatch.setenv("CUBESTORE_PORT", "3030")
    monkeypatch.setenv("PORT", "4000")
    # Node reads these too: they could preload code into the server.
    monkeypatch.setenv("NODE_OPTIONS", "--require /elsewhere/hook.js")
    monkeypatch.setenv("NODE_PATH", "/elsewhere/node_modules")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "kept")
    fake = FakePopen(lines=["is listening on {port}"])
    with local_main.serve(export_dir, source, popen=fake):
        assert "NODE_OPTIONS" not in fake.env
        assert "NODE_PATH" not in fake.env
        assert "CUBEJS_SCHEMA_PATH" not in fake.env
        assert "CUBEJS_PG_SQL_PORT" not in fake.env
        assert "CUBESTORE_PORT" not in fake.env
        assert fake.env["PORT"] != "4000"
        assert fake.env["GOOGLE_CLOUD_PROJECT"] == "kept"
        assert fake.env["PATH"] == os.environ["PATH"]
        assert fake.env["HOME"] == os.environ["HOME"]


def test_serve_picks_free_ports(export_dir, source):
    held = socket.socket()
    held.bind(("127.0.0.1", 0))
    held.listen()
    fake = FakePopen(lines=["is listening on {port}"])
    with local_main.serve(export_dir, source, popen=fake):
        assert int(fake.env["PORT"]) != held.getsockname()[1]
        # production mode with no Cube Store installed spawns none
        assert not [k for k in fake.env if k.startswith("CUBESTORE")]
    held.close()


class Lingering:
    """A server that outlives SIGTERM's grace; `hang_after_kill` keeps it
    past the wait after SIGKILL too."""

    pid = 525252

    def __init__(self, hang_after_kill=False):
        self.hang_after_kill = hang_after_kill
        self.waits = []

    def wait(self, timeout=None):
        self.waits.append(timeout)
        if len(self.waits) == 1 or self.hang_after_kill:
            raise subprocess.TimeoutExpired("cubejs-server", timeout or 0)
        return -9


@pytest.mark.parametrize("hang_after_kill", [False, True])
def test_stop_reaps_the_server_after_sigkill(monkeypatch, hang_after_kill):
    sent = []
    monkeypatch.setattr(local_main.os, "killpg", lambda pgid, sig: sent.append(sig))
    proc = Lingering(hang_after_kill)

    local_main._stop(proc, grace_s=0.01)

    assert sent == [signal.SIGTERM, signal.SIGKILL]
    # Waited again after the kill, so no zombie is left; a timeout there is
    # not an error.
    assert proc.waits == [0.01, 5]


def test_serve_stops_group_when_body_raises(export_dir, source, killed):
    fake = FakePopen(lines=["is listening on {port}"])
    with pytest.raises(RuntimeError):
        with local_main.serve(export_dir, source, popen=fake):
            raise RuntimeError
    assert killed == [fake.pid]


@pytest.mark.parametrize("sig", HANDLED)
def test_a_signal_stops_the_group_and_restores_handlers(
    export_dir, source, killed, sig
):
    before = _handlers()
    fake = FakePopen(lines=["is listening on {port}"])
    with pytest.raises(SystemExit) as caught:
        with local_main.serve(export_dir, source, popen=fake):
            # Installed, or the signal below would end the test process.
            assert signal.getsignal(sig) is not before[sig]
            signal.raise_signal(sig)
            pytest.fail("the signal did not stop the block")
    assert caught.value.code == 128 + sig
    assert killed == [fake.pid]
    assert _handlers() == before


def test_handlers_are_restored_after_a_normal_block(export_dir, source):
    before = _handlers()
    fake = FakePopen(lines=["is listening on {port}"])
    with local_main.serve(export_dir, source, popen=fake):
        assert signal.getsignal(signal.SIGTERM) is not before[signal.SIGTERM]
    assert _handlers() == before


class SignalledWhileStopping(FakePopen):
    """A server whose stop is interrupted by `sig`, as a second Ctrl-C or
    `kill` would."""

    def __init__(self, lines, sig):
        super().__init__(lines)
        self.sig = sig
        self.waited = 0

    def wait(self, timeout=None):
        self.waited += 1
        signal.raise_signal(self.sig)
        return self.returncode


@pytest.mark.parametrize("first", [None, signal.SIGTERM])
def test_a_signal_during_cleanup_raises_after_the_stop_and_restore(
    export_dir, source, killed, first
):
    before = _handlers()
    fake = SignalledWhileStopping(["is listening on {port}"], signal.SIGHUP)
    with pytest.raises(SystemExit) as caught:
        with local_main.serve(export_dir, source, popen=fake):
            if first is not None:
                signal.raise_signal(first)
    # The stop ran to its end, then the held signal exited, handlers back.
    assert fake.waited == 1 and killed == [fake.pid]
    assert caught.value.code == 128 + signal.SIGHUP
    assert _handlers() == before


@pytest.mark.parametrize(
    "error",
    [
        pipeline.Refusal("cubejs-server exited (1) before listening; log x:\ntail"),
        RuntimeError("Cube timed out"),
    ],
)
def test_a_signal_during_cleanup_names_the_error_it_replaces(
    export_dir, source, capsys, error
):
    fake = SignalledWhileStopping(["is listening on {port}"], signal.SIGHUP)
    with pytest.raises(SystemExit) as caught:
        with local_main.serve(export_dir, source, popen=fake):
            raise error
    assert caught.value.code == 128 + signal.SIGHUP
    err = capsys.readouterr().err
    first = str(error).splitlines()[0]
    assert f"{type(error).__name__}: {first}" in err
    # One line, never the traceback or the rest of the message.
    assert len(err.strip().splitlines()) == 1 and "tail" not in err


def test_a_second_signal_during_cleanup_prints_nothing_for_the_first(
    export_dir, source, capsys
):
    fake = SignalledWhileStopping(["is listening on {port}"], signal.SIGHUP)
    with pytest.raises(SystemExit):
        with local_main.serve(export_dir, source, popen=fake):
            signal.raise_signal(signal.SIGTERM)
    assert capsys.readouterr().err == ""


def test_a_signal_ignored_before_the_block_stays_ignored(export_dir, source):
    real = signal.getsignal(signal.SIGHUP)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        before = _handlers()
        fake = FakePopen(lines=["is listening on {port}"])
        with local_main.serve(export_dir, source, popen=fake):
            assert signal.getsignal(signal.SIGHUP) == signal.SIG_IGN
            assert signal.getsignal(signal.SIGTERM) is not before[signal.SIGTERM]
            # Ignored, as under `nohup`: the block carries on.
            signal.raise_signal(signal.SIGHUP)
        assert _handlers() == before
    finally:
        signal.signal(signal.SIGHUP, real)


def test_serve_off_the_main_thread_installs_no_handler(export_dir, source, killed):
    before = signal.getsignal(signal.SIGTERM)
    seen = []

    def run():
        fake = FakePopen(lines=["is listening on {port}"])
        with local_main.serve(export_dir, source, popen=fake):
            seen.append(signal.getsignal(signal.SIGTERM))

    t = threading.Thread(target=run)
    t.start()
    t.join()
    assert seen == [before]
    assert killed == [424242]


def test_the_detacher_starts_a_session_and_asks_for_the_parent_death_signal(
    monkeypatch,
):
    calls = []
    monkeypatch.setattr(local_main.os, "setsid", lambda: calls.append("setsid"))
    monkeypatch.setattr(local_main, "_PRCTL", lambda *a: calls.append(a))
    local_main._detacher(os.getppid())()
    assert calls == ["setsid", (local_main.PR_SET_PDEATHSIG, signal.SIGTERM)]


def test_the_detacher_exits_when_the_validator_is_already_gone(monkeypatch):
    exits = []
    monkeypatch.setattr(local_main.os, "setsid", lambda: None)
    monkeypatch.setattr(local_main, "_PRCTL", lambda *a: 0)
    monkeypatch.setattr(local_main.os, "_exit", exits.append)
    local_main._detacher(os.getppid() + 1)()
    assert exits == [1]


def test_serve_refuses_with_log_tail_on_timeout(export_dir, source, killed):
    fake = FakePopen(lines=["Error: cannot connect"])
    with pytest.raises(pipeline.Refusal, match="cannot connect"):
        with local_main.serve(
            export_dir, source, popen=fake, timeout_s=0.2, poll_s=0.05
        ):
            pass
    assert killed == [fake.pid]


def test_serve_refuses_when_server_exits_early(export_dir, source):
    fake = FakePopen(lines=["boom"], returncode=1)
    with pytest.raises(pipeline.Refusal, match="exited"):
        with local_main.serve(export_dir, source, popen=fake, timeout_s=5):
            pass
