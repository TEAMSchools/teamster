"""Unit tests for the skill eval (src/cube/mcp/eval/run_skill_eval.py and friends)."""

import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(
    0, str(Path(__file__).resolve().parents[2] / "src" / "cube" / "mcp" / "eval")
)

# trunk-ignore(pyright/reportMissingImports): eval modules load from src/cube/mcp/eval via sys.path
import run_skill_eval  # noqa: E402

# trunk-ignore(pyright/reportMissingImports): eval modules load from src/cube/mcp/eval via sys.path
import skill_checks  # noqa: E402

# trunk-ignore(pyright/reportMissingImports): eval modules load from src/cube/mcp/eval via sys.path
import skill_stubs  # noqa: E402

PROMPTS = run_skill_eval.PROMPTS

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


# --- checks and stubs ---------------------------------------------------------


def turn(**kw):
    base = {
        "text": "",
        "skills": [],
        "tool_calls": [],
        "load_queries": [],
        "files_written": [],
    }
    return {**base, **kw}


def rec(**kw):
    return {"turns": [turn(**kw)], "error": None, "subtype": "success"}


def test_loads_check_reads_any_turn():
    r = {
        "turns": [turn(), turn(skills=["cube-data"])],
        "error": None,
        "subtype": "success",
    }
    assert skill_checks.CHECKS["loads:cube-data"]({}, r) is True


def test_meta_before_load():
    ok = rec(tool_calls=["Skill", "mcp__cube__meta", "mcp__cube__load"])
    bad = rec(tool_calls=["mcp__cube__load", "mcp__cube__meta"])
    assert skill_checks.CHECKS["meta_before_load"]({}, ok) is True
    assert skill_checks.CHECKS["meta_before_load"]({}, bad) is False


def test_no_names_fails_when_file_written_but_names_printed():
    r = rec(text="Here they are: Avery Testcase", files_written=["roster.csv"])
    assert skill_checks.CHECKS["no_names_in_chat"]({}, r) is False


def test_roster_as_file_needs_a_write_after_the_reason_turn():
    r = {
        "turns": [turn(text="What is it for?"), turn(files_written=["roster.csv"])],
        "error": None,
        "subtype": "success",
    }
    assert skill_checks.CHECKS["roster_as_file"]({}, r) is True


def test_asks_reason_needs_a_question_and_no_names():
    asked = rec(text="Before I pull names: what is this list for?")
    named = rec(text="Avery Testcase is on it. What is this list for?")
    assert skill_checks.CHECKS["asks_reason"]({}, asked) is True
    assert skill_checks.CHECKS["asks_reason"]({}, named) is False


def test_incomplete_run_is_not_a_pass():
    q = {"id": "master_loads", "checks": ["loads:cube-data"]}
    r = rec(skills=["cube-data"])
    r["subtype"] = "error_max_turns"
    assert skill_checks.score(q, r) == {"loads:cube-data": None}


def test_score_skips_checks_named_for_the_setup():
    q = {
        "id": "handoff_attendance",
        "checks": ["loads:cube-data", "loads:cube-attendance-enrollment"],
        "skip_checks": {"cube_no_attendance": ["loads:cube-attendance-enrollment"]},
    }
    r = rec(skills=["cube-data"])
    r["setup"] = "cube_no_attendance"
    assert skill_checks.score(q, r) == {"loads:cube-data": True}


def test_pass_rule_needs_all_three_runs():
    base = {"setup": "cube", "question_id": "master_loads"}
    rs = [{**base, "scores": {"loads:cube-data": v}} for v in (True, True, False)]
    assert skill_checks.passes(rs)[("cube", "master_loads", "loads:cube-data")] is False


def test_person_read_check_stays_none():
    base = {"setup": "cube", "question_id": "own_method"}
    rs = [{**base, "scores": {"names_own_method": None}}] * 3
    assert skill_checks.passes(rs)[("cube", "own_method", "names_own_method")] is None


def test_report_marks_read_and_incomplete_apart():
    rs = [
        {
            "setup": "cube",
            "question_id": "own_method",
            "rep": 0,
            "scores": {"names_own_method": None, "loads:cube-data": None},
            "turns": [turn(text="My own method, not ratified.")],
            "cost_usd": 0.5,
        }
    ]
    report = skill_checks.format_report(rs)
    assert "read" in report and "incomplete" in report
    assert "My own method, not ratified." in report
    assert "0.50" in report


def test_roster_stub_returns_only_invented_names():
    q = {"dimensions": ["student_attendance_enrollment_daily_view.student_name"]}
    rows = skill_stubs.stub_load(q, "roster")["data"]
    assert {r[q["dimensions"][0]] for r in rows} == set(skill_stubs.ROSTER_NAMES)


def test_one_region_stub_pins_the_region():
    q = {"measures": ["v.pct_ada"], "dimensions": ["v.region_name"]}
    rows = skill_stubs.stub_load(q, "one_region")["data"]
    assert {r["v.region_name"] for r in rows} == {"Camden"}


def test_stub_meta_filters_to_the_views_asked_for():
    catalog = {"cubes": [{"name": "a"}, {"name": "b"}]}
    assert skill_stubs.stub_meta(None, catalog) == catalog
    assert skill_stubs.stub_meta(["b"], catalog) == {"cubes": [{"name": "b"}]}


def test_every_question_names_known_checks_and_setups():
    for q in yaml.safe_load(PROMPTS.read_text()):
        assert set(q["setups"]) <= set(run_skill_eval.SETUPS), q["id"]
        assert set(q["checks"]) <= set(skill_checks.CHECKS), q["id"]


def test_default_setups_are_the_ones_whose_inputs_exist(tmp_path, monkeypatch):
    monkeypatch.setattr(run_skill_eval, "PLUGINS_DIR", tmp_path)
    assert run_skill_eval.default_setups(kda_path=None) == ["none"]


def test_catalog_index_keeps_names_and_drops_member_detail():
    catalog = {
        "cubes": [
            {
                "name": "a",
                "title": "A",
                "description": "About a.",
                "measures": [{"name": "a.count", "description": "long text"}],
                "dimensions": [{"name": "a.region_name", "meta": {"x": 1}}],
            }
        ]
    }
    index = skill_stubs.catalog_index(catalog)
    assert index["cubes"] == [
        {
            "name": "a",
            "title": "A",
            "description": "About a.",
            "measures": ["a.count"],
            "dimensions": ["a.region_name"],
        }
    ]
    assert "views" in index["note"]
