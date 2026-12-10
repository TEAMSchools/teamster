"""List uv.lock version changes between a git ref and another ref or the worktree.

Usage: uv run python .claude/skills/update-dependencies/scripts/uv_lock_diff.py \
    [OLD_REF] [NEW_REF]

OLD_REF defaults to HEAD~1; NEW_REF defaults to the uv.lock on disk. Prints one
tab-separated row per changed package: bump kind, name, old, new, and `direct`
when pyproject.toml names it. Majors and minors sort first.
"""

import re
import subprocess
import sys
import tomllib
from pathlib import Path


def versions(text: str) -> dict[str, str]:
    return {p["name"]: p.get("version", "") for p in tomllib.loads(text)["package"]}


def lock_at(ref: str) -> str:
    # trunk-ignore(bandit/B603,bandit/B607): fixed git command; ref is a CLI arg
    return subprocess.check_output(["git", "show", f"{ref}:uv.lock"], text=True)


def bump(old: str, new: str) -> str:
    if not old:
        return "added"
    if not new:
        return "removed"
    o, n = old.split("."), new.split(".")
    if o[0] != n[0]:
        return "major"
    if o[:2] != n[:2]:
        return "minor"
    return "patch"


def main() -> None:
    old_ref = sys.argv[1] if len(sys.argv) > 1 else "HEAD~1"
    old = versions(lock_at(old_ref))
    new = versions(
        lock_at(sys.argv[2]) if len(sys.argv) > 2 else Path("uv.lock").read_text()
    )
    pyproject = tomllib.loads(Path("pyproject.toml").read_text())
    specs = pyproject["project"]["dependencies"] + [
        s for g in pyproject.get("dependency-groups", {}).values() for s in g
    ]
    direct = {re.split(r"[\s<>=!~\[@;]", s, maxsplit=1)[0].lower() for s in specs}

    order = {"major": 0, "minor": 1, "added": 2, "removed": 3, "patch": 4}
    rows = [
        (bump(old.get(n, ""), new.get(n, "")), n, old.get(n, ""), new.get(n, ""))
        for n in sorted(old.keys() | new.keys())
        if old.get(n) != new.get(n)
    ]
    for kind, name, o, n in sorted(rows, key=lambda r: (order[r[0]], r[1])):
        print(
            kind, name, o or "-", n or "-", "direct" if name in direct else "", sep="\t"
        )


if __name__ == "__main__":
    checks = [("1.2.3", "2.0.0", "major"), ("1.2.3", "1.3.0", "minor")]
    checks += [("1.2.3", "1.2.4", "patch"), ("", "1.0", "added")]
    if any(bump(o, n) != want for o, n, want in checks):
        raise SystemExit("bump() self-check failed")
    main()
