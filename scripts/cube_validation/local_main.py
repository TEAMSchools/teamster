"""Resolve, check and export `origin/main`'s Cube source for a local server.

The validator's `--local-main` path serves `main`'s Cube project from a
throwaway export, so the verdict reflects `main` and not the working tree.
The export borrows `node_modules` from the main checkout, so the lockfile
there must match `main`'s.
"""

from __future__ import annotations

import contextlib
import io
import os
import secrets
import shutil
import signal
import socket
import subprocess
import tarfile
import tempfile
import time
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path

from .pipeline import Refusal

CUBE_DIR = "src/cube"
BQ_PROJECT = "teamster-332318"


@dataclass(frozen=True)
class Source:
    """`origin/main`'s commit and the tree hash of its `src/cube`."""

    commit: str
    tree: str

    def to_json(self) -> dict:
        return {"commit": self.commit, "tree": self.tree}

    @classmethod
    def from_json(cls, data: dict | None) -> Source | None:
        if not data:
            return None
        return cls(commit=data["commit"], tree=data["tree"])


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


def main_source(repo: Path, *, fetch: bool = True) -> Source:
    """The commit and `src/cube` tree of `origin/main`, fetched first.

    Raises:
        Refusal: The fetch failed, or `origin/main` has no `src/cube`.
    """
    if fetch:
        try:
            _git(repo, "fetch", "origin", "main")
        except _GitFailed as e:
            raise Refusal(
                f"git fetch origin main failed: {e.reason}; "
                "local-main needs a current origin/main"
            ) from e
    return Source(
        commit=_rev(repo, "origin/main"),
        tree=_rev(repo, f"origin/main:{CUBE_DIR}"),
    )


def main_tree(repo: Path, *, fetch: bool = True) -> str:
    """The tree hash of `origin/main`'s `src/cube`."""
    return main_source(repo, fetch=fetch).tree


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


def check_lockfile(repo: Path) -> None:
    """Refuse unless the main checkout's lockfile is `origin/main`'s.

    Raises:
        Refusal: The lockfile is missing or differs, so borrowed
            `node_modules` may not fit.
    """
    lock = main_checkout(repo) / CUBE_DIR / "package-lock.json"
    if not lock.is_file():
        raise Refusal(
            f"{lock} is missing; update the main checkout and run `npm ci` in src/cube"
        )
    want = _rev(repo, f"origin/main:{CUBE_DIR}/package-lock.json")
    have = _git(repo, "hash-object", str(lock)).stdout.strip()
    if have != want:
        raise Refusal(
            f"{lock} differs from origin/main's package-lock.json; "
            "update the main checkout and run `npm ci` in src/cube"
        )


def export(repo: Path, source: Source, cache_root: Path) -> Path:
    """Extract `source`'s `src/cube` into the cache and link `node_modules`.

    The directory is keyed by tree hash and reused when present.

    Raises:
        Refusal: The main checkout has no `node_modules`, or git could not
            archive `source.commit`.
    """
    modules = main_checkout(repo) / CUBE_DIR / "node_modules"
    if not modules.is_dir():
        raise Refusal(f"{modules} is missing; run `npm ci` in {modules.parent}")

    dest = cache_root / "local-main" / source.tree
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix=".export-", dir=dest.parent))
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
                    tar.extract(member, tmp, filter="data")
            (tmp / "node_modules").symlink_to(modules)
            tmp.rename(dest)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
    return dest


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
    except ProcessLookupError:
        pass


@contextlib.contextmanager
def serve(
    export_dir: Path,
    source: Source,
    *,
    popen=subprocess.Popen,
    timeout_s: float = 180.0,
    poll_s: float = 0.5,
) -> Generator[LocalCube, None, None]:
    """Run `cubejs-server` on `export_dir` for the length of the block.

    Production mode with no Cube Store installed spawns none, so only the API
    port needs to be free. The server runs in its own process group, and that
    group alone is stopped on exit.

    Raises:
        Refusal: The server exited, or did not listen within `timeout_s`.
    """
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
    with log.open("w") as out:
        proc = popen(
            ["npx", "cubejs-server"],
            cwd=export_dir,
            env={**os.environ, **settings},
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    try:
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
            url=f"http://localhost:{port}/cubejs-api/v1", secret=secret, source=source
        )
    finally:
        _stop(proc)
