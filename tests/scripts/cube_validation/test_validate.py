import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

# trunk-ignore(pyright/reportAttributeAccessIssue): conftest.py registers cube_validation
from cube_validation import config, latest, results, validate

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation.moment import Build

from .test_cli import FakeCube, _file

BUILD = Build(
    datetime(2026, 10, 22, 20, 30, tzinfo=timezone.utc),
    datetime(2026, 10, 22, 20, 44, tzinfo=timezone.utc),
    "job-1",
)

TEXT = """\
view: v
fact: m.fct
comparisons:
  - id: c1
    measure: avg_ada
    confirmed: true
decisions:
  - id: f1
    comparison: c1
    formula: true
    call: domain_owner
    reason: the owner picks
    task: ""
    answer: domain_owner
    fingerprints: { kinds: all_rows_matched, measure: m-old, sheet: s1 }
  - id: f2
    comparison: c1
    formula: true
    call: domain_owner
    reason: the owner picks again
    task: ""
    fingerprints: { kinds: all_rows_matched, measure: m-other, sheet: s1 }
  - id: f-old
    comparison: c1
    formula: true
    call: domain_owner
    reason: written before kinds
    task: ""
    fingerprints: { cube: abc, dashboard: def }
  - id: cause1
    comparison: c1
    cause: { side: cube, label: a label }
    call: deliberate
    reason: counted differently
    task: ""
    fingerprints: { explanation: abc }
"""


def _cfg(tmp_path: Path, text: str = TEXT):
    path = tmp_path / "v.yml"
    path.write_text(text)
    return path, config.load_view_config(path)


def _result(measure: str | None = "m-old") -> latest.Latest:
    data: dict = {"measures": {"c1": measure}} if measure is not None else {}
    return latest.Latest(BUILD, "f", "e", "t", data)


def test_find_rekeys_rekeys_a_current_comparison_whose_reading_changed(tmp_path):
    _, cfg = _cfg(tmp_path)

    got = validate.find_rekeys(cfg, {"c1": _result()}, {"c1": "m-new"}, {})

    assert got == [validate.Rekey("c1", "m-old", "m-new", ("f1",))]


def test_find_rekeys_skips_a_comparison_that_is_not_current(tmp_path):
    _, cfg = _cfg(tmp_path)

    stale = {"c1": "Cube's SQL changed"}
    assert validate.find_rekeys(cfg, {"c1": _result()}, {"c1": "m-new"}, stale) == []


def test_find_rekeys_leaves_a_decision_on_another_measure(tmp_path):
    _, cfg = _cfg(tmp_path)

    got = validate.find_rekeys(cfg, {"c1": _result("m-x")}, {"c1": "m-new"}, {})

    assert got == [validate.Rekey("c1", "m-x", "m-new", ())]


def test_find_rekeys_fills_a_result_with_no_measure(tmp_path):
    _, cfg = _cfg(tmp_path)

    got = validate.find_rekeys(cfg, {"c1": _result(None)}, {"c1": "m-new"}, {})

    assert got == [validate.Rekey("c1", "", "m-new", ())]


def test_find_rekeys_skips_old_rule_and_cause_decisions(tmp_path):
    _, cfg = _cfg(tmp_path)

    got = validate.find_rekeys(cfg, {"c1": _result()}, {"c1": "m-new"}, {})

    assert not {"f-old", "cause1"} & set(got[0].decisions)


def test_find_rekeys_ignores_an_unchanged_or_unread_comparison(tmp_path):
    _, cfg = _cfg(tmp_path)

    assert validate.find_rekeys(cfg, {"c1": _result()}, {"c1": "m-old"}, {}) == []
    assert validate.find_rekeys(cfg, {"c1": _result()}, {}, {}) == []
    assert validate.find_rekeys(cfg, {}, {"c1": "m-new"}, {}) == []


def _kept(tmp_path, cfg):
    folder = latest.folder(tmp_path / "v", cfg.fact)
    latest.write(folder, "c1", _result())
    run_json = tmp_path / "run.json"
    run_json.write_text(json.dumps({"measure_fingerprints": {"c1": "m-old", "x": "y"}}))
    return folder, run_json


def _raw(path):
    return yaml.safe_load(path.read_text())["decisions"]


def test_apply_rekeys_changes_only_the_measure(tmp_path):
    path, cfg = _cfg(tmp_path)
    folder, run_json = _kept(tmp_path, cfg)
    expected = _raw(path)
    expected[0]["fingerprints"]["measure"] = "m-new"

    validate.apply_rekeys(
        path,
        cfg,
        [validate.Rekey("c1", "m-old", "m-new", ("f1",))],
        results_dir=folder,
        run_json=run_json,
    )

    assert _raw(path) == expected
    assert latest.read_all(folder, "")["c1"].data["measures"]["c1"] == "m-new"
    assert json.loads(run_json.read_text())["measure_fingerprints"] == {
        "c1": "m-new",
        "x": "y",
    }


def test_apply_rekeys_writes_no_result_when_the_file_write_fails(tmp_path, monkeypatch):
    path, cfg = _cfg(tmp_path)
    folder, run_json = _kept(tmp_path, cfg)
    original = path.read_text()
    run_before = run_json.read_text()
    real = config.write_decision
    calls = []

    def flaky(p, decision, **kw):
        calls.append(decision["id"])
        if len(calls) == 2:
            raise config.ConfigError("disk full")
        real(p, decision, **kw)

    monkeypatch.setattr(config, "write_decision", flaky)

    with pytest.raises(config.ConfigError):
        validate.apply_rekeys(
            path,
            cfg,
            [validate.Rekey("c1", "m-old", "m-new", ("f1", "f2"))],
            results_dir=folder,
            run_json=run_json,
        )

    assert path.read_text() == original
    assert latest.read_all(folder, "")["c1"].data["measures"]["c1"] == "m-old"
    assert run_json.read_text() == run_before


def test_a_failed_result_write_is_repaired_by_the_next_find(tmp_path):
    path, cfg = _cfg(tmp_path)
    folder, _ = _kept(tmp_path, cfg)
    # The file was re-keyed but the result write failed.
    path.write_text(TEXT.replace("measure: m-old", "measure: m-new"))
    cfg = config.load_view_config(path)

    got = validate.find_rekeys(cfg, latest.read_all(folder, ""), {"c1": "m-new"}, {})

    assert got == [validate.Rekey("c1", "m-old", "m-new", ())]


def test_rekey_lines_name_each_comparison_and_the_file(tmp_path):
    path = tmp_path / "v.yml"
    lines = validate.rekey_lines(
        [validate.Rekey("c1", "m-old", "m-new", ("f1", "f2"))], path
    )

    assert len(lines) == 2
    assert "c1" in lines[0] and "f1" in lines[0] and "f2" in lines[0]
    assert str(path) in lines[1] and "commit" in lines[1].lower()
    assert validate.rekey_lines([], path) == []


def test_rekey_lines_ask_for_no_commit_when_no_decision_changed(tmp_path):
    path = tmp_path / "v.yml"
    lines = validate.rekey_lines([validate.Rekey("c1", "m-old", "m-new", ())], path)

    assert len(lines) == 1
    assert "no decision held the old fingerprint" in lines[0]


def test_set_run_measures_with_old_skips_a_run_holding_another_reading(tmp_path):
    run = tmp_path / "run.json"
    run.write_text(
        json.dumps({"measure_fingerprints": {"c1": "m-older", "c2": "m-old", "c3": ""}})
    )

    results.set_run_measures(
        run,
        {"c1": "m-new", "c2": "m-new", "c3": "m-new", "c4": "m-new"},
        old={"c1": "m-old", "c2": "m-old", "c3": "m-old", "c4": "m-old"},
    )

    assert json.loads(run.read_text())["measure_fingerprints"] == {
        "c1": "m-older",
        "c2": "m-new",
        "c3": "m-new",
        "c4": "m-new",
    }


def test_set_run_measures_and_saved_decisions_fingerprint(tmp_path):
    _, cfg = _cfg(tmp_path)
    cache = tmp_path / "cache"
    assert results.saved_decisions_fingerprint(cfg, cache) == ""
    run = cache / cfg.view / "2026" / "run.json"
    run.parent.mkdir(parents=True)
    run.write_text(json.dumps({"fact": cfg.fact, "decisions_fingerprint": "d1"}))

    results.set_run_measures(run, {"c1": "m-new"})

    assert results.saved_decisions_fingerprint(cfg, cache) == "d1"
    assert json.loads(run.read_text())["measure_fingerprints"] == {"c1": "m-new"}


def test_a_failed_run_json_write_is_repaired_by_the_next_find(tmp_path, monkeypatch):
    path, cfg = _cfg(tmp_path)
    folder, run_json = _kept(tmp_path, cfg)
    rekey = validate.Rekey("c1", "m-old", "m-new", ("f1",))

    def fail(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(results, "set_run_measures", fail)
    with pytest.raises(OSError):
        validate.apply_rekeys(path, cfg, [rekey], results_dir=folder, run_json=run_json)

    cfg = config.load_view_config(path)
    got = validate.find_rekeys(cfg, latest.read_all(folder, ""), {"c1": "m-new"}, {})
    assert got == [validate.Rekey("c1", "m-old", "m-new", ())]


def test_find_rekeys_reads_a_null_measures_key(tmp_path):
    _, cfg = _cfg(tmp_path)
    held = latest.Latest(BUILD, "f", "e", "t", {"measures": None})

    got = validate.find_rekeys(cfg, {"c1": held}, {"c1": "m-new"}, {})

    assert got == [validate.Rekey("c1", "", "m-new", ())]


# --- the deployed check ------------------------------------------------------

SCHOOLS = {"A", "B"}


def _deployed(tmp_path, cloud, local=None):
    """The deployed check of `test_cli.YML`'s comparison on 2 fake Cubes."""
    cfg = config.load_view_config(_file(tmp_path))
    return validate.deployed_check(
        cfg,
        cfg.comparisons,
        local=local or FakeCube(),
        cloud=cloud,
        schools=SCHOOLS,
        cloud_host="cube.test",
        tree="t1",
    )


def test_deployed_check_finds_the_same_sql(tmp_path):
    cloud = FakeCube()
    # The school list comes in another order; its fingerprint does not move.
    cloud.schools = ["B", "A"]

    got = _deployed(tmp_path, cloud)

    assert got == validate.Deployed("cube.test", "t1", ("ada-region",), (), ())
    # The cell query, and the row query of a comparison with `rows`.
    assert len(cloud.compiled_queries) == 2
    assert validate.deployed_lines(got) == [
        "Cube Cloud (cube.test) compiles 1 of 1 comparisons the same."
    ]


def test_deployed_check_lists_a_comparison_compiled_differently(tmp_path):
    cloud = FakeCube()
    # FakeCube's `exprs` reaches dimensions only; one changed member suffices.
    cloud.exprs = {"regions_region_name": "upper(`t`.regions_region_name)"}

    got = _deployed(tmp_path, cloud)

    assert got.same == () and got.differs == ("ada-region",)
    lines = validate.deployed_lines(got)
    assert lines[0] == "Cube Cloud (cube.test) compiles 0 of 1 comparisons the same."
    assert "ada-region" in lines[1]


def test_deployed_check_lists_a_member_cloud_cannot_compile(tmp_path):
    cloud = FakeCube()
    cloud.dropped = {"v.avg_daily_attendance"}

    got = _deployed(tmp_path, cloud)

    assert got.same == got.differs == ()
    assert got.cannot_compile == (
        ("ada-region", "Cube GET /sql: v.avg_daily_attendance not found"),
    )
    assert "v.avg_daily_attendance not found" in validate.deployed_lines(got)[1]


def test_deployed_check_leaves_out_what_the_local_cube_cannot_compile(tmp_path):
    local = FakeCube()
    local.dropped = {"v.avg_daily_attendance"}

    got = _deployed(tmp_path, FakeCube(), local=local)

    assert (got.same, got.differs, got.cannot_compile) == ((), (), ())


def test_deployed_file_holds_ids_only(tmp_path):
    run_json = tmp_path / "run" / "run.json"
    run_json.parent.mkdir()
    d = validate.Deployed(
        "cube.test",
        "t1",
        ("a",),
        ("b",),
        (("c", "Cube GET /sql: SELECT secret_col FROM x not found"),),
    )

    validate.write_deployed(run_json, d)

    text = (run_json.parent / validate.DEPLOYED_FILE).read_text()
    assert json.loads(text) == {
        "cube_host": "cube.test",
        "tree": "t1",
        "same": ["a"],
        "differs": ["b"],
        "cannot_compile": ["c"],
    }
    assert "not found" not in text and "SELECT" not in text


def test_why_not_deployed_names_both_variables_in_fixed_text(tmp_path):
    cfg = config.load_view_config(_file(tmp_path))
    why = validate._why_not_deployed(
        cfg, cfg, unset=["CUBE_API_SECRET"], cloud_host="cube.test"
    )
    assert why == "set CUBE_REST_URL and CUBE_API_SECRET to check it"
