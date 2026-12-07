"""Unit tests for the skill eval (src/cube/mcp/eval/run_skill_eval.py and friends)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parents[2] / "src" / "cube" / "mcp" / "eval")
)

# trunk-ignore(pyright/reportMissingImports): eval modules load from src/cube/mcp/eval via sys.path
import run_skill_eval  # noqa: E402

_HAS_PLUGIN = run_skill_eval.PLUGINS_DIR.joinpath("ktaf-cube").is_dir()


def test_skill_names_strip_plugin_prefix():
    calls = [
        {"name": "Skill", "input": {"skill": "ktaf-cube:cube-data"}},
        {"name": "Skill", "input": {"skill": "cube-assessments"}},
        {"name": "mcp__cube__meta", "input": {}},
    ]
    assert run_skill_eval.skill_names(calls) == ["cube-data", "cube-assessments"]


def test_missing_org_instructions_stops(tmp_path):
    with pytest.raises(SystemExit, match="--org-instructions"):
        run_skill_eval.read_org_instructions(tmp_path / "absent.md")
    with pytest.raises(SystemExit, match="--org-instructions"):
        run_skill_eval.read_org_instructions(None)


def test_bad_kda_path_stops(tmp_path):
    with pytest.raises(SystemExit, match="--kda-path"):
        run_skill_eval.plugin_paths("cube_kda", kda_path=tmp_path, workdir=tmp_path)


@pytest.mark.skipif(not _HAS_PLUGIN, reason="plugin not built yet")
def test_no_attendance_setup_copies_plugin_without_that_skill(tmp_path):
    (path,) = run_skill_eval.plugin_paths(
        "cube_no_attendance", kda_path=None, workdir=tmp_path
    )
    assert path.is_relative_to(tmp_path)
    assert (path / "skills" / "cube-data").is_dir()
    assert not (path / "skills" / "cube-attendance-enrollment").exists()


def test_setup_none_loads_no_plugin(tmp_path):
    assert run_skill_eval.plugin_paths("none", kda_path=None, workdir=tmp_path) == []
