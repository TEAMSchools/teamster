"""Offline invariants for the runner image (Dockerfile text; nothing is built)."""

import fnmatch
import re
from pathlib import Path

RUNNER_DIR = Path(__file__).parents[2] / ".k8s/claude-runner/runner"
DOCKERFILE = (RUNNER_DIR / "Dockerfile").read_text()
IGNORE = (RUNNER_DIR / "Dockerfile.dockerignore").read_text()

SECRET_HINTS = (".env", ".pem", ".key", ".ssh", ".kube", "credentials", "secret")


def instructions() -> list[str]:
    """Dockerfile instructions with line continuations joined, comments dropped."""
    joined = re.sub(r"\\\n", " ", DOCKERFILE)
    return [
        line.strip()
        for line in joined.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def ignore_patterns() -> list[str]:
    return [
        line.strip()
        for line in IGNORE.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def test_base_and_tools_are_pinned_by_digest():
    refs = []
    for line in instructions():
        if line.startswith("FROM "):
            refs.append(line.split()[1])
        elif line.startswith("COPY ") and "--from=" in line:
            refs.extend(re.findall(r"--from=(\S+)", line))
    # a COPY --from naming an earlier build stage needs no digest
    stages = {
        line.split()[-1]
        for line in instructions()
        if line.startswith("FROM ") and " AS " in line
    }
    refs = [r for r in refs if r not in stages]
    assert refs
    for ref in refs:
        assert "@sha256:" in ref, ref


def test_claude_version_floor():
    match = re.search(
        r"^ARG CLAUDE_CODE_VERSION=(\d+)\.(\d+)\.(\d+)$", DOCKERFILE, re.M
    )
    assert match
    assert tuple(int(p) for p in match.groups()) >= (2, 1, 328)


def test_installs_managed_settings_as_root():
    lines = instructions()
    install = next(
        i
        for i, line in enumerate(lines)
        if "install-claude-managed-settings.sh" in line and line.startswith("RUN ")
    )
    users = [
        (i, line.split()[1]) for i, line in enumerate(lines) if line.startswith("USER ")
    ]
    # the last USER before the install is root
    before = [u for i, u in users if i < install]
    assert before and before[-1] == "root"


def test_removes_sudo_and_never_installs_op_gcloud_gh():
    assert re.search(r"apt-get purge[^\n]*\bsudo\b", re.sub(r"\\\n", " ", DOCKERFILE))
    assert "/etc/sudoers.d" in DOCKERFILE
    for line in instructions():
        if line.startswith("RUN ") and re.search(r"(install|add)\b", line):
            assert not re.search(
                r"\b(1password|op|gcloud|google-cloud-cli|gh)\b", line
            ), line


def test_runs_as_vscode():
    users = [line.split()[1] for line in instructions() if line.startswith("USER ")]
    assert users[-1] == "vscode"


def test_dockerignore_is_an_allowlist():
    patterns = ignore_patterns()
    assert patterns[0] == "*"
    includes = [p[1:] for p in patterns if p.startswith("!")]
    for p in includes:
        assert not any(hint in p.lower() for hint in SECRET_HINTS), p
    for line in instructions():
        if not line.startswith("COPY ") or "--from=" in line:
            continue
        args = [a for a in line.split()[1:] if not a.startswith("--")]
        for src in args[:-1]:
            src = src.rstrip("/")
            assert any(
                fnmatch.fnmatch(src, p)
                or p.startswith(src + "/")
                or src.startswith(p + "/")
                for p in includes
            ), f"{src} is not re-included"


def test_rewrites_baked_package_links_to_absolute_before_moving():
    deps = next(line for line in instructions() if "dbt deps" in line)
    assert "readlink -f" in deps
    assert deps.index("readlink -f") < deps.index(" mv ")
