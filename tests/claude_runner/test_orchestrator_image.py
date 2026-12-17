"""Offline invariants for the orchestrator image (Dockerfile text; nothing is built)."""

import fnmatch
import re
from pathlib import Path

ORCH_DIR = Path(__file__).parents[2] / ".k8s/claude-runner/orchestrator"
DOCKERFILE = (ORCH_DIR / "Dockerfile").read_text()
IGNORE = (ORCH_DIR / "Dockerfile.dockerignore").read_text()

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


def arg(name: str) -> str:
    match = re.search(rf"^ARG {name}=(\S+)$", DOCKERFILE, re.M)
    assert match, name
    return match.group(1)


def test_base_is_pinned_by_digest():
    froms = [line.split()[1] for line in instructions() if line.startswith("FROM ")]
    assert froms
    for ref in froms:
        assert re.search(r"@sha256:[0-9a-f]{64}$", ref), ref


def test_kubectl_is_pinned_and_checksum_verified():
    assert re.fullmatch(r"v\d+\.\d+\.\d+", arg("KUBECTL_VERSION"))
    assert "dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl" in DOCKERFILE
    assert re.fullmatch(r"[0-9a-f]{64}", arg("KUBECTL_SHA256"))
    # the checksum is pinned here, not fetched from the host that serves the binary
    assert "kubectl.sha256" not in DOCKERFILE
    assert any(
        "${KUBECTL_SHA256}" in line and "sha256sum -c" in line
        for line in instructions()
    )


def test_claude_is_pinned_and_checksum_verified():
    assert re.fullmatch(r"\d+\.\d+\.\d+", arg("CLAUDE_CODE_VERSION"))
    assert re.fullmatch(r"[0-9a-f]{64}", arg("CLAUDE_CODE_SHA256"))
    assert "claude-code-releases/${CLAUDE_CODE_VERSION}/linux-x64/claude" in DOCKERFILE
    assert any(
        "${CLAUDE_CODE_SHA256}" in line and "sha256sum -c" in line
        for line in instructions()
    )


def test_claude_version_floor():
    major, minor, patch = (int(p) for p in arg("CLAUDE_CODE_VERSION").split("."))
    assert (major, minor, patch) >= (2, 1, 328)


def test_bakes_hook_and_template():
    lines = [line for line in instructions() if line.startswith("COPY ")]
    hook = next(line for line in lines if "orchestrator/spawn-runner" in line)
    assert "--chmod=0555" in hook
    assert hook.endswith("/etc/claude/hooks/spawn-runner")
    template = next(line for line in lines if "runner/job-template.yaml" in line)
    assert template.endswith("/etc/claude/job-template.yaml")


def test_runs_as_non_root_with_a_home():
    users = [line.split()[1] for line in instructions() if line.startswith("USER ")]
    assert users
    assert users[-1] not in ("root", "0")
    assert any("useradd" in line and "--create-home" in line for line in instructions())


def test_entrypoint_is_claude():
    assert 'ENTRYPOINT ["claude"]' in DOCKERFILE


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
