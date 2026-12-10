"""Resolve, check and export `origin/main`'s Cube source for a local server.

The validator's `--local-main` path serves `main`'s Cube project from a
throwaway export, so the verdict reflects `main` and not the working tree.
The export borrows `node_modules` from the main checkout, so the lockfile
there must match `main`'s, and so must what `npm ci` installed from it.
"""

from __future__ import annotations

import contextlib
import ctypes
import fnmatch
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from collections.abc import Callable, Generator
from dataclasses import dataclass
from pathlib import Path

from .pipeline import Refusal

CUBE_DIR = "src/cube"
# Under `src/cube`, what the server never reads: the validator's files and
# committed verdicts, the MCP server, tests and docs. Listed by exclusion, so
# a file added anywhere else is in the fingerprint (`served_tree`) at once.
# `scripts/asana_sync.py` keeps its own copy; a test holds the two equal.
UNSERVED_DIRS = ("validation/", "mcp/")
UNSERVED_NAMES = ("*.test.js", "*.live.js", "*.md")
# Cube compiles the model folder's `.js`, `.yml`, `.yaml`, `.jinja` and `.py`
# files, at any depth; `UNSERVED_NAMES` leave out nothing there, so every
# file under it counts, the rest included: failing closed, a file Cube may
# come to read never escapes the fingerprint.
MODEL_DIR = "model/"
BQ_PROJECT = "teamster-332318"
SERVER_PACKAGE = "@cubejs-backend/server"
SERVER_BIN = Path("node_modules/.bin/cubejs-server")
# Settings the server reads from the process; inherited ones could serve
# another model (`CUBEJS_SCHEMA_PATH`), open other ports, or have Node load
# code from outside the export (`NODE_OPTIONS`, `NODE_PATH`), so none pass.
CUBE_SETTING_PREFIXES = ("CUBEJS_", "CUBESTORE_")
CUBE_SETTING_NAMES = ("PORT", "NODE_OPTIONS", "NODE_PATH")
PR_SET_PDEATHSIG = 1
# What `export` and `serve` leave in the cache's `local-main/`: export
# folders (`<tree[:12]>-<random>`) and server logs (`<tree>-<port>.log`).
LEFTOVER = re.compile(r"[0-9a-f]{12}-[^/]+|[0-9a-f]+-[0-9]+\.log")
# Older than this, a leftover belongs to no running command: a stop that
# skipped its cleanup (SIGTERM before `serve` handles it) or a finished log.
LEFTOVER_AGE_S = 86400.0


@dataclass(frozen=True)
class Source:
    """`origin/main`'s commit and the fingerprint of what the Cube server
    reads in its `src/cube` (`served_tree`), kept as `tree` in the JSON that
    runs and `members.json` record."""

    commit: str
    tree: str

    def to_json(self) -> dict:
        return {"commit": self.commit, "tree": self.tree}


class _GitFailed(Refusal):
    """A git command exited nonzero; `reason` is the last line it printed."""

    def __init__(self, args: tuple[str, ...], reason: str):
        super().__init__(f"git {' '.join(args)} failed: {reason}")
        self.reason = reason


def _last_line(stderr: str | bytes | None) -> str:
    if isinstance(stderr, bytes):
        stderr = stderr.decode(errors="replace")
    lines = [line.strip() for line in (stderr or "").splitlines() if line.strip()]
    return lines[-1] if lines else "no error output"


def _git(repo: Path, *args: str, text: bool = True) -> subprocess.CompletedProcess:
    """Run git in `repo`.

    Raises:
        Refusal: git is not installed, or the command failed (`_GitFailed`);
            the message is one line, never a traceback.
    """
    try:
        # trunk-ignore(bandit/B603,bandit/B607): git from PATH, arguments built in this module
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            check=True,
            capture_output=True,
            text=text,
        )
    except FileNotFoundError as e:
        raise Refusal(
            "git is not installed or not on PATH; --local-main needs it"
        ) from e
    except subprocess.CalledProcessError as e:
        raise _GitFailed(args, _last_line(e.stderr)) from e


def _rev(repo: Path, rev: str) -> str:
    return _git(repo, "rev-parse", rev).stdout.strip()


def served(path: str) -> bool:
    """Whether the Cube server may read `path`, a file under `src/cube` named
    from the repository root (`UNSERVED_DIRS`; `UNSERVED_NAMES` outside
    `MODEL_DIR`)."""
    inner = path.removeprefix(f"{CUBE_DIR}/")
    name = inner.rsplit("/", 1)[-1]
    if inner.startswith(UNSERVED_DIRS):
        return False
    return inner.startswith(MODEL_DIR) or not any(
        fnmatch.fnmatchcase(name, pattern) for pattern in UNSERVED_NAMES
    )


def served_fingerprint(listing: str) -> str:
    """The sha1 of the mode, object id and path of each served file (`served`)
    in `listing`, the output of `git ls-tree -r -z --full-tree <commit> --
    src/cube/`, one line each, sorted; empty when it holds none.

    Unlike the tree id of `src/cube`, it does not move when only a file the
    server never reads changes: a merged validation file, say, leaves every
    local run's verdicts standing.
    """
    lines = []
    for record in listing.split("\0"):
        if not record:
            continue
        meta, path = record.split("\t", 1)
        mode, _, oid = meta.split(" ")
        if path.startswith(f"{CUBE_DIR}/") and served(path):
            lines.append(f"{mode} {oid} {path}")
    if not lines:
        return ""
    return hashlib.sha1(
        "\n".join(sorted(lines)).encode(), usedforsecurity=False
    ).hexdigest()


def served_tree(repo: Path, commit: str) -> str:
    """The fingerprint of what the Cube server reads in `commit`'s `src/cube`
    (`served_fingerprint`); empty when it has none."""
    listing = _git(
        repo, "ls-tree", "-r", "-z", "--full-tree", commit, "--", f"{CUBE_DIR}/"
    ).stdout
    return served_fingerprint(listing)


def main_source(repo: Path) -> Source:
    """The commit of `origin/main`, fetched first, and the fingerprint of
    what the Cube server reads in its `src/cube` (`served_tree`).

    Raises:
        Refusal: The fetch failed, or `origin/main` has no `src/cube` file
            the server reads.
    """
    try:
        _git(repo, "fetch", "origin", "main")
    except _GitFailed as e:
        raise Refusal(
            f"git fetch origin main failed: {e.reason}; "
            "local-main needs a current origin/main"
        ) from e
    commit = _rev(repo, "origin/main")
    if not (tree := served_tree(repo, commit)):
        raise Refusal(f"origin/main:{CUBE_DIR} holds no file the Cube server reads")
    return Source(commit=commit, tree=tree)


def main_tree(repo: Path) -> str:
    """The fingerprint of what the Cube server reads in `origin/main`'s
    `src/cube` (`served_tree`)."""
    return main_source(repo).tree


def repo_root(path: Path) -> Path:
    """The top of the git repository holding `path`, a directory.

    Raises:
        Refusal: `path` is in no git repository.
    """
    try:
        top = _git(path, "rev-parse", "--show-toplevel").stdout.strip()
    except _GitFailed as e:
        raise Refusal(f"{path} is in no git repository: {e.reason}") from e
    return Path(top)


def main_checkout(repo: Path) -> Path:
    """The main checkout, whether `repo` is it or one of its worktrees."""
    common = _git(
        repo, "rev-parse", "--path-format=absolute", "--git-common-dir"
    ).stdout.strip()
    return Path(common).parent


def _versions(lock: dict, names: list[str]) -> dict[str, str | None]:
    packages = lock.get("packages") or {}
    return {n: (packages.get(f"node_modules/{n}") or {}).get("version") for n in names}


def check_lockfile(repo: Path) -> None:
    """Refuse unless the main checkout's lockfile is `origin/main`'s, and its
    `node_modules` holds the versions that lockfile pins.

    The installed versions are read from npm's record of what it installed
    (`node_modules/.package-lock.json`), for `@cubejs-backend/server` and every
    other direct dependency of `src/cube`: a matching lockfile proves nothing
    about a `node_modules` installed before it changed.

    Raises:
        Refusal: The lockfile is missing or differs, or `node_modules` was not
            installed from it, so borrowed `node_modules` may not fit.
    """
    cube = main_checkout(repo) / CUBE_DIR
    lock = cube / "package-lock.json"
    fix = "update the main checkout and run `npm ci` in src/cube"
    if not lock.is_file():
        raise Refusal(f"{lock} is missing; {fix}")
    want = _rev(repo, f"origin/main:{CUBE_DIR}/package-lock.json")
    have = _git(repo, "hash-object", str(lock)).stdout.strip()
    if have != want:
        raise Refusal(f"{lock} differs from origin/main's package-lock.json; {fix}")

    installed = cube / "node_modules" / ".package-lock.json"
    try:
        pinned = json.loads(lock.read_text())
        found = json.loads(installed.read_text())
    except (OSError, ValueError) as e:
        raise Refusal(f"cannot read {installed} ({e}); run `npm ci` in {cube}") from e
    root: dict = (pinned.get("packages") or {}).get("") or {}
    direct: list[str] = [str(n) for n in root.get("dependencies") or {}]
    names = sorted({SERVER_PACKAGE, *direct})
    want_versions = _versions(pinned, names)
    if want_versions[SERVER_PACKAGE] is None:
        raise Refusal(f"{lock} pins no {SERVER_PACKAGE}; {fix}")
    have_versions = _versions(found, names)
    if differ := [n for n in names if have_versions[n] != want_versions[n]]:
        raise Refusal(
            f"{cube / 'node_modules'} was not installed from origin/main's "
            f"package-lock.json ({', '.join(differ)}); run `npm ci` in {cube}"
        )


def _sweep(parent: Path, max_age_s: float = LEFTOVER_AGE_S) -> None:
    """Remove the export folders and server logs in `parent` older than
    `max_age_s`; a newer one may be another session's, in use. Links are
    removed, never followed; a name this module does not write is left."""
    cutoff = time.time() - max_age_s
    for path in parent.iterdir():
        if not LEFTOVER.fullmatch(path.name):
            continue
        try:
            if path.lstat().st_mtime >= cutoff:
                continue
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path, ignore_errors=True)
            elif path.name.endswith(".log"):
                path.unlink()
        except OSError:
            continue


@contextlib.contextmanager
def export(repo: Path, source: Source, cache_root: Path) -> Generator[Path, None, None]:
    """Extract `source`'s `src/cube` into a new directory under the cache for
    the length of the block, and link `node_modules`.

    Exported again for every command and removed after it: a directory kept
    between commands could be edited and then served under `main`'s tree.
    Only the link to `node_modules` is removed, never what it points to.
    Leftovers of earlier commands older than a day are removed first
    (`_sweep`).

    Raises:
        Refusal: The main checkout has no `node_modules`, or git could not
            archive `source.commit`.
    """
    modules = main_checkout(repo) / CUBE_DIR / "node_modules"
    if not modules.is_dir():
        raise Refusal(f"{modules} is missing; run `npm ci` in {modules.parent}")

    parent = cache_root / "local-main"
    parent.mkdir(parents=True, exist_ok=True)
    _sweep(parent)
    dest = Path(tempfile.mkdtemp(prefix=f"{source.tree[:12]}-", dir=parent))
    try:
        archive = _git(
            repo, "archive", "--format=tar", source.commit, CUBE_DIR, text=False
        ).stdout
        prefix = f"{CUBE_DIR}/"
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            for member in tar.getmembers():
                if not member.name.startswith(prefix):
                    continue
                member.name = member.name[len(prefix) :]
                tar.extract(member, dest, filter="data")
        (dest / "node_modules").symlink_to(modules)
        yield dest
    finally:
        shutil.rmtree(dest, ignore_errors=True)


@dataclass(frozen=True)
class LocalCube:
    """A running local Cube server: its API url, signing secret and source."""

    url: str
    secret: str
    source: Source


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _log_tail(log: Path, n: int = 20) -> str:
    return "\n".join(log.read_text(errors="replace").splitlines()[-n:])


def _stop(proc, grace_s: float = 10.0) -> None:
    """Stop the server's process group only, never anything else on the host."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=grace_s)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            # Reap it, so it leaves no zombie; one SIGKILL cannot end yet
            # (stuck in the kernel) is left to the parent-death signal.
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=5)
    except ProcessLookupError:
        pass


def _load_prctl():
    """libc's `prctl`, or None off Linux or where it cannot be loaded."""
    if not sys.platform.startswith("linux"):
        return None
    try:
        return ctypes.CDLL(None, use_errno=True).prctl
    except (OSError, AttributeError):
        return None


_PRCTL = _load_prctl()


def _detacher(parent: int) -> Callable[[], None]:
    """The `preexec_fn` that puts the server in its own session and, on Linux,
    has the kernel send it SIGTERM when the validator dies, however it dies.

    It runs in the child between fork and exec, so libc is loaded beforehand,
    in the parent (`_PRCTL`).
    """

    def detach() -> None:
        os.setsid()
        if _PRCTL is not None:
            _PRCTL(PR_SET_PDEATHSIG, signal.SIGTERM)
            # The validator died before the request took hold.
            if os.getppid() != parent:
                os._exit(1)

    return detach


def _server_settings() -> dict[str, str]:
    """The validator's process settings without any Cube or Node loader setting
    (`CUBE_SETTING_PREFIXES`, `CUBE_SETTING_NAMES`)."""
    return {
        k: v
        for k, v in os.environ.items()
        if not (k.startswith(CUBE_SETTING_PREFIXES) or k in CUBE_SETTING_NAMES)
    }


@contextlib.contextmanager
def _signals_stop_the_block() -> Generator[Callable[[], None], None, None]:
    """Turn SIGTERM and SIGHUP into `SystemExit` for the length of the block,
    so the block's `finally` stops the server instead of Python exiting past
    it; the previous handlers come back after.

    Yields the call that holds later signals, for the cleanup itself: one
    that lands after it is recorded, not raised, so it cannot interrupt the
    stop, and becomes `SystemExit` once the previous handlers are back, after
    a stderr line naming any error the block was raising. A
    signal whose previous disposition is to ignore it (SIGHUP under `nohup`)
    keeps it. Python sets signal handlers only from the main thread;
    elsewhere none is installed, and the kernel's parent-death signal is left
    to stop the server.
    """
    if threading.current_thread() is not threading.main_thread():
        yield lambda: None
        return
    stopping = False
    held: list[int] = []

    def handle(signum, frame):
        if stopping:
            held.append(signum)
            return
        raise SystemExit(128 + signum)

    def hold() -> None:
        nonlocal stopping
        stopping = True

    previous = {
        sig: signal.signal(sig, handle)
        for sig in (signal.SIGTERM, signal.SIGHUP)
        if signal.getsignal(sig) != signal.SIG_IGN
    }
    raising: BaseException | None = None
    try:
        yield hold
    except BaseException as exc:
        raising = exc
        raise
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        if held:
            # The held signal's exit replaces what the block was raising; a
            # real error (a Refusal, a crash) is named so it is not lost. A
            # first signal's own exit needs no line.
            if raising is not None and not isinstance(
                raising, (SystemExit, GeneratorExit)
            ):
                lines = str(raising).splitlines()
                print(
                    f"Stopped by signal {held[0]} while raising "
                    f"{type(raising).__name__}: {lines[0] if lines else ''}",
                    file=sys.stderr,
                )
            raise SystemExit(128 + held[0])


@contextlib.contextmanager
def serve(
    export_dir: Path,
    source: Source,
    *,
    popen=subprocess.Popen,
    timeout_s: float = 180.0,
    poll_s: float = 0.5,
) -> Generator[LocalCube, None, None]:
    """Run the export's own `cubejs-server` for the length of the block.

    The server is exec'd from the borrowed `node_modules`, never through
    `npx`, so nothing is fetched from the registry. It inherits no Cube
    setting from the validator (`_server_settings`), only the ones set here.
    Production mode with no Cube Store installed spawns none, so only the API
    port needs to be free. The server runs in its own session, and that
    group alone is stopped on exit, an exit on SIGTERM or SIGHUP included.

    Raises:
        Refusal: The export has no `cubejs-server`, or the server exited or
            did not listen within `timeout_s`.
    """
    server = export_dir / SERVER_BIN
    if not server.is_file():
        raise Refusal(
            f"{server} is missing; run `npm ci` in src/cube of the main checkout"
        )
    port = _free_port()
    secret = secrets.token_hex(32)
    settings = {
        "CUBEJS_DB_TYPE": "bigquery",
        "CUBEJS_DB_BQ_PROJECT_ID": BQ_PROJECT,
        "NODE_ENV": "production",
        "CUBEJS_DEV_MODE": "false",
        "CUBEJS_REFRESH_WORKER": "false",
        # No Cube Store locally; production mode otherwise fails every /load.
        "CUBEJS_CACHE_AND_QUEUE_DRIVER": "memory",
        "CUBEJS_API_SECRET": secret,
        "PORT": str(port),
    }
    log = export_dir.parent / f"{source.tree}-{port}.log"
    with _signals_stop_the_block() as hold:
        proc = None
        try:
            with log.open("w") as out:
                proc = popen(
                    [str(server)],
                    cwd=export_dir,
                    env={**_server_settings(), **settings},
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    preexec_fn=_detacher(os.getpid()),
                )
            needle = f"is listening on {port}"
            deadline = time.monotonic() + timeout_s
            while needle not in log.read_text(errors="replace"):
                if proc.poll() is not None:
                    raise Refusal(
                        f"cubejs-server exited ({proc.poll()}) before listening; "
                        f"log {log}:\n{_log_tail(log)}"
                    )
                if time.monotonic() >= deadline:
                    raise Refusal(
                        f"cubejs-server not listening after {timeout_s:.0f}s; "
                        f"log {log}:\n{_log_tail(log)}"
                    )
                time.sleep(poll_s)
            yield LocalCube(
                url=f"http://localhost:{port}/cubejs-api/v1",
                secret=secret,
                source=source,
            )
        finally:
            # A signal from here on is held until the group is stopped.
            hold()
            if proc is not None:
                _stop(proc)
