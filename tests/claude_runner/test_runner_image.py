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
    joined = re.sub(r"\\\n", " ", DOCKERFILE)
    # sudo's pre-removal script refuses without this when root has no password
    assert re.search(r"SUDO_FORCE_REMOVE=yes apt-get purge[^\n]*\bsudo\b", joined)
    # and the build fails if sudo survives anyway
    assert re.search(r"!\s*command -v sudo", joined)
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


def test_dockerignore_reincludes_are_literal_paths():
    # BuildKit does not re-include a wildcard path under a folder `*` excluded:
    # `!src/dbt/*/packages.yml` sent an empty src/dbt, and fnmatch above (where
    # `*` crosses `/`) passed it.
    includes = [p[1:] for p in ignore_patterns() if p.startswith("!")]
    assert not [p for p in includes if any(c in p for c in "*?[")]


def test_dockerignore_keeps_local_dbt_files_out():
    # COPY src/dbt is a layer of its own, so a later rm does not remove what a
    # local build sent: dotfiles (dotenv files, virtualenvs) and build output.
    patterns = ignore_patterns()
    assert "src/dbt" in [p[1:] for p in patterns if p.startswith("!")]
    for name in (".*", "*.log", "dbt_packages", "dbt_internal_packages", "target"):
        assert f"src/dbt/**/{name}" in patterns, name


def test_dbt_needs_no_network_beyond_bigquery():
    # The session's egress allows no dbt host: dbt must not phone home, check
    # for updates, or download its BigQuery driver at run time.
    lines = instructions()
    env = "\n".join(line for line in lines if line.startswith("ENV "))
    # both names: the run showed the pair works, not which name dbt reads
    assert "DBT_SEND_ANONYMOUS_USAGE_STATS=false" in env
    assert "DBT_ENGINE_SEND_ANONYMOUS_USAGE_STATS=false" in env
    assert "DBT_DISABLE_VERSION_CHECK=true" in env
    (i,) = [n for n, line in enumerate(lines) if "dbt system install-drivers" in line]
    assert "! -name 'libadbc_driver_bigquery-*' -delete" in lines[i]
    # the driver cache is per-user: bake it as the session user
    users = [line.split()[1] for line in lines[:i] if line.startswith("USER ")]
    assert users[-1] == "vscode"


def test_dbt_bake_fails_when_kipptaf_is_missing():
    deps = next(line for line in instructions() if "dbt deps" in line)
    assert "test -d /opt/dbt-packages/kipptaf" in deps
    assert deps.index(" done") < deps.index("test -d /opt/dbt-packages/kipptaf")


def test_rewrites_baked_package_links_to_absolute_before_moving():
    deps = next(line for line in instructions() if "dbt deps" in line)
    assert "readlink -f" in deps
    assert deps.index("readlink -f") < deps.index(" mv ")


def test_bakes_a_full_clone_for_repository_folder():
    lines = instructions()
    clone = [line for line in lines if "git clone" in line]
    assert len(clone) == 1
    assert "https://github.com/TEAMSchools/teamster.git" in clone[0]
    assert "/workspaces/teamster" in clone[0]
    assert "--depth" not in clone[0]
    assert "chown -R vscode:vscode /workspaces/teamster" in clone[0]
    # the clone is the final state of that path: nothing deletes it afterwards
    assert not any("rm -rf /workspaces/teamster" in line for line in lines)
    # the deps work happens in a scratch copy that is deleted
    assert any("rm -rf /tmp/teamster-build" in line for line in lines)


def test_claude_binary_is_checksum_verified():
    match = re.search(r"^ARG CLAUDE_CODE_SHA256=([0-9a-f]{64})$", DOCKERFILE, re.M)
    assert match
    orchestrator = (RUNNER_DIR.parent / "orchestrator/Dockerfile").read_text()
    assert match.group(1) in orchestrator  # same version, same artifact
    assert any(
        "${CLAUDE_CODE_SHA256}" in line and "sha256sum -c" in line
        for line in instructions()
    )
