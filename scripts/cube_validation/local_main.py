"""Resolve, check and export `origin/main`'s Cube source for a local server.

The validator's `--local-main` path serves `main`'s Cube project from a
throwaway export, so the verdict reflects `main` and not the working tree.
The export borrows `node_modules` from the main checkout, so the lockfile
there must match `main`'s.
"""

from __future__ import annotations

import io
import shutil
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .pipeline import Refusal

CUBE_DIR = "src/cube"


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


def _git(repo: Path, *args: str, text: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=text,
    )


def _rev(repo: Path, rev: str) -> str:
    return _git(repo, "rev-parse", rev).stdout.strip()


def main_source(repo: Path, *, fetch: bool = True) -> Source:
    """The commit and `src/cube` tree of `origin/main`, fetched first.

    Raises:
        Refusal: The fetch failed.
    """
    if fetch:
        try:
            _git(repo, "fetch", "origin", "main")
        except subprocess.CalledProcessError as e:
            raise Refusal(
                f"git fetch origin main failed: {e.stderr.strip()}; "
                "local-main needs a current origin/main"
            ) from e
    return Source(
        commit=_rev(repo, "origin/main"),
        tree=_rev(repo, f"origin/main:{CUBE_DIR}"),
    )


def main_tree(repo: Path, *, fetch: bool = True) -> str:
    """The tree hash of `origin/main`'s `src/cube`."""
    return main_source(repo, fetch=fetch).tree


def main_checkout(repo: Path) -> Path:
    """The main checkout, whether `repo` is it or one of its worktrees."""
    common = _git(
        repo, "rev-parse", "--path-format=absolute", "--git-common-dir"
    ).stdout.strip()
    return Path(common).parent


def check_lockfile(repo: Path) -> None:
    """Refuse unless the main checkout's lockfile is `origin/main`'s.

    Raises:
        Refusal: The lockfiles differ, so borrowed `node_modules` may not fit.
    """
    lock = main_checkout(repo) / CUBE_DIR / "package-lock.json"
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
        Refusal: The main checkout has no `node_modules`.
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
