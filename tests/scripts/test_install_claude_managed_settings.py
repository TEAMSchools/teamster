import os
import shutil
import stat
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = "scripts/install-claude-managed-settings.sh"
SOURCES = {
    "managed-settings.json": ".claude/managed/managed-settings.json",
    "hooks/check-sensitive.sh": ".claude/hooks/check-sensitive.sh",
    "hooks/check-output.sh": ".claude/hooks/check-output.sh",
}


def _run(prefix: Path, cwd: Path = REPO) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(REPO / SCRIPT)],
        cwd=cwd,
        env={**os.environ, "PREFIX": str(prefix)},
        capture_output=True,
        text=True,
        check=False,
    )


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def _assert_installed(prefix: Path) -> None:
    assert _mode(prefix) == 0o755
    assert _mode(prefix / "hooks") == 0o755
    for dest, src in SOURCES.items():
        installed = prefix / dest
        assert installed.read_bytes() == (REPO / src).read_bytes()
        expected = 0o644 if dest.endswith(".json") else 0o755
        assert _mode(installed) == expected


def test_installs_three_files_with_modes(tmp_path: Path) -> None:
    prefix = tmp_path / "claude-code"
    result = _run(prefix)
    assert result.returncode == 0, result.stderr
    _assert_installed(prefix)


def test_rerun_overwrites(tmp_path: Path) -> None:
    prefix = tmp_path / "claude-code"
    assert _run(prefix).returncode == 0
    result = _run(prefix)
    assert result.returncode == 0, result.stderr
    _assert_installed(prefix)


def test_missing_source_fails_without_partial_install(tmp_path: Path) -> None:
    tree = tmp_path / "repo"
    for src in SOURCES.values():
        if src.endswith("check-output.sh"):
            continue
        (tree / src).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / src, tree / src)

    prefix = tmp_path / "claude-code"
    result = _run(prefix, cwd=tree)
    assert result.returncode != 0
    assert not (prefix / "managed-settings.json").exists()
