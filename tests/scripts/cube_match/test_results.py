import dataclasses
import json
import shutil
from pathlib import Path

import pytest

# trunk-ignore(pyright/reportMissingImports): registered by conftest.py
from cube_match import dashfile, model_meta, results, run, verdicts

FIXTURE = Path(__file__).parent / "fixtures" / "model_meta"
M = "demo_view.count_students"


def _sheet(name="BAN 1", measures=(M,)):
    return dashfile.Sheet(
        name=name,
        measure="count_students",
        cube_query={"measures": list(measures), "dimensions": ["demo_view.region"]},
        sql="SELECT 1",
        keys=["region"],
        decimals=0,
        percent=False,
        filters=[
            dashfile.FilterMap("Region", "region", "demo_view.region"),
            dashfile.FilterMap("Has IEP", "iep", None),
        ],
        formulas=[dashfile.Formula("n", "a", "b", "2026-12-22", "", {})],
    )


def _dashboard(sheets=None):
    return dashfile.Dashboard(
        key="lit_dashboard",
        workbook="wb",
        views=["demo_view"],
        owner_role="Teaching & Learning",
        asana_task="1",
        raw_members={},
        sheets=sheets or [_sheet()],
        rules=[],
    )


def _run(names=("BAN 1",)):
    r = run.RunResult("lit_dashboard", "production", "2026-12-22", steps_reached=7)
    r.default = {
        n: {
            "match": 2,
            "differ": 0,
            "dashboard_only": 0,
            "cube_only": 0,
            "zero_vs_blank": 0,
            "no_dashboard_rows": False,
            "no_cube_rows": False,
        }
        for n in names
    }
    r.missing_in_cube = {n: ["Has IEP"] for n in names}
    return r


def _entries(d, r, fp="a1", mart="m1"):
    v = verdicts.sheet_verdicts(d, r)
    return results.entries(d, r, v, {M: fp}, {M: mart}, "2026-12-22")


def test_an_entry_records_its_slices_and_fingerprints():
    e = _entries(_dashboard(), _run())["BAN 1"]
    assert e["state"] == "pass"
    assert e["sliced_by"] == ["demo_view.region", "Region"]
    assert e["missing_in_cube"] == ["Has IEP"]
    assert e["fingerprints"] == {M: "a1"}
    assert e["mart_fingerprints"] == {M: "m1"}
    assert e["checked_on"] == "2026-12-22"


def test_merge_keeps_entries_for_sheets_not_checked():
    old = {"entries": {"BAN 2": {"state": "pass"}, "BAN 1": {"state": "fail"}}}
    new = results.merge(old, {"BAN 1": {"state": "pass"}}, {"validated": False})
    assert new["entries"] == {"BAN 2": {"state": "pass"}, "BAN 1": {"state": "pass"}}
    assert new["validated"] is False


def test_an_entry_under_an_old_fingerprint_is_not_current():
    result = {"entries": _entries(_dashboard(), _run(), fp="old")}
    assert results.current_states(result, {M: "new"}, {M: "m1"}, {}) == {}
    assert results.current_states(result, {M: "old"}, {M: "m1"}, {}) == {
        "BAN 1": "pass"
    }
    assert results.current_states(result, {M: "old"}, {M: "m2"}, {}) == {}


def test_entries_hold_no_cell_keys_or_students():
    r = _run()
    r.details = [{"sheet": "BAN 1", "key": ("Newark",), "where": "x"}]
    text = json.dumps(_entries(_dashboard(), r))
    assert "Newark" not in text


@pytest.fixture
def model(tmp_path):
    shutil.copytree(FIXTURE, tmp_path / "m")
    return tmp_path / "m" / "model", tmp_path / "m" / "marts"


def test_apply_to_model_writes_the_measure_verdict(model):
    d = _dashboard()
    changes = results.apply_to_model(
        d,
        {"BAN 1": "pass"},
        "lit_dashboard",
        "2026-12-22",
        *model,
        {M: "a1"},
        {M: "m1"},
    )
    assert changes == [(M, "", "pass")]
    block = model_meta.read_validation(model_meta.locate(M, *model))
    assert block == {
        "state": "pass",
        "checked_on": "2026-12-22",
        "dashboards": {"lit_dashboard": "pass"},
        "sql_fingerprints": {"demo_view": "a1"},
        "mart_fingerprint": "m1",
    }


def test_apply_to_model_keeps_other_dashboards(model):
    loc = model_meta.locate(M, *model)
    model_meta.write_validation(
        loc,
        {
            "state": "fail",
            "checked_on": "2026-12-01",
            "dashboards": {"other": "fail"},
            "sql_fingerprints": {"demo_view": "a1"},
            "mart_fingerprint": "m1",
        },
    )
    results.apply_to_model(
        _dashboard(),
        {"BAN 1": "pass"},
        "lit_dashboard",
        "2026-12-22",
        *model,
        {M: "a1"},
        {M: "m1"},
    )
    block = model_meta.read_validation(loc)
    assert block["dashboards"] == {"other": "fail", "lit_dashboard": "pass"}
    assert block["state"] == "fail"


def test_a_measure_on_an_unchecked_sheet_waits(model):
    d = _dashboard(sheets=[_sheet("BAN 1"), _sheet("BAN 2")])
    results.apply_to_model(
        d,
        {"BAN 1": "pass"},
        "lit_dashboard",
        "2026-12-22",
        *model,
        {M: "a1"},
        {M: "m1"},
    )
    block = model_meta.read_validation(model_meta.locate(M, *model))
    assert block["state"] == "in_progress"


def test_a_skipped_sheet_entry_is_not_written():
    d = _dashboard(sheets=[_sheet(), dataclasses.replace(_sheet("T"), skip="title")])
    assert list(_entries(d, _run())) == ["BAN 1"]


N = "demo_view.pct_proficient"


def test_sheets_for_picks_every_sheet_showing_the_measure():
    d = _dashboard(sheets=[_sheet("BAN 1"), _sheet("BAN 2", (N,)), _sheet("BAN 3")])
    assert results.sheets_for(d, [M]) == ["BAN 1", "BAN 3"]


def test_sheets_for_rejects_an_unknown_measure():
    with pytest.raises(ValueError, match="demo_view.nope"):
        results.sheets_for(_dashboard(), ["demo_view.nope"])


def test_pending_skips_sheets_with_a_current_entry():
    d = _dashboard(sheets=[_sheet("BAN 1"), _sheet("BAN 2")])
    result = {"entries": _entries(_dashboard(), _run())}
    assert results.pending(d, result, {M: "a1"}, {M: "m1"}) == ["BAN 2"]


def test_pending_returns_a_sheet_checked_under_an_old_fingerprint():
    result = {"entries": _entries(_dashboard(), _run(), fp="old")}
    assert results.pending(_dashboard(), result, {M: "a1"}, {M: "m1"}) == ["BAN 1"]


def test_status_lists_each_measure_and_what_is_left():
    d = _dashboard(sheets=[_sheet("BAN 1"), _sheet("BAN 2")])
    result = {"entries": _entries(_dashboard(), _run())}
    text = results.status_text(d, result, {M: "a1"}, {M: "m1"})
    assert f"{M}  in_progress  1/2 sheets" in text
    assert "to run: BAN 2" in text


def test_status_lists_missing_in_cube_once_per_caption():
    d = _dashboard(sheets=[_sheet("BAN 1"), _sheet("BAN 2")])
    text = results.status_text(d, None, {M: "a1"}, {M: "m1"})
    assert text.count("Has IEP") == 1
    assert "- Has IEP: BAN 1, BAN 2" in text


def test_an_unlocatable_measure_does_not_drop_its_sheet(model):
    d = _dashboard(sheets=[_sheet("BAN 1"), _sheet("BAN 2", (M, "demo_view.nope"))])
    changes = results.apply_to_model(
        d,
        {"BAN 1": "pass"},
        "lit_dashboard",
        "2026-12-22",
        *model,
        {M: "a1"},
        {M: "m1"},
    )
    assert changes == [(M, "", "in_progress")]


def test_an_unlocatable_measure_does_not_keep_its_sheet_pending():
    d = _dashboard(sheets=[_sheet("BAN 1", (M, "demo_view.nope"))])
    v = verdicts.sheet_verdicts(d, _run())
    result = {
        "entries": results.entries(d, _run(), v, {M: "a1"}, {M: "m1"}, "2026-12-22")
    }
    assert "demo_view.nope" not in result["entries"]["BAN 1"]["fingerprints"]
    assert results.pending(d, result, {M: "a1"}, {M: "m1"}) == []


def test_one_measure_through_2_views_takes_the_worse_verdict(model):
    d = _dashboard(
        sheets=[_sheet("A", (M,)), _sheet("B", ("demo_wide.count_students",))]
    )
    fps = {M: "a1", "demo_wide.count_students": "a1"}
    marts = {M: "m1", "demo_wide.count_students": "m1"}
    results.apply_to_model(
        d, {"A": "fail", "B": "pass"}, "lit_dashboard", "2026-12-22", *model, fps, marts
    )
    block = model_meta.read_validation(model_meta.locate(M, *model))
    assert block["dashboards"] == {"lit_dashboard": "fail"}
    assert block["sql_fingerprints"] == {"demo_view": "a1", "demo_wide": "a1"}


def test_a_partial_run_keeps_the_last_full_runs_summary():
    old = {"validated": True, "checked_at": "full", "entries": {"A": {"state": "pass"}}}
    run_json = {"validated": False, "checked_at": "partial"}
    new = results.merge(old, {"B": {"state": "pass"}}, run_json, partial=True)
    assert (new["validated"], new["checked_at"]) == (True, "full")
    assert sorted(new["entries"]) == ["A", "B"]


def _rule(sheet="BAN 1", text="Self-contained students."):
    return dashfile.Rule(
        id="sc",
        text=text,
        higher="dashboard",
        students="SELECT 1 AS student",
        expected=(1, 10),
        kind="deliberate",
        task=None,
        sheets=[sheet],
    )


def test_a_new_rule_makes_its_sheets_entry_pending():
    d = _dashboard()
    result = {"entries": _entries(d, _run())}
    assert results.pending(d, result, {M: "a1"}, {M: "m1"}) == []
    d.rules = [_rule()]
    assert results.pending(d, result, {M: "a1"}, {M: "m1"}) == ["BAN 1"]


def test_a_changed_rule_makes_its_sheets_entry_pending():
    d = _dashboard()
    d.rules = [_rule()]
    result = {"entries": _entries(d, _run())}
    assert results.pending(d, result, {M: "a1"}, {M: "m1"}) == []
    d.rules = [_rule(text="Self-contained students, reworded.")]
    assert results.pending(d, result, {M: "a1"}, {M: "m1"}) == ["BAN 1"]


def test_a_rule_on_another_sheet_leaves_the_entry_current():
    d = _dashboard()
    result = {"entries": _entries(d, _run())}
    d.rules = [_rule(sheet="Other")]
    assert results.pending(d, result, {M: "a1"}, {M: "m1"}) == []


def test_pending_leaves_out_sheets_with_a_draft_formula():
    draft = dataclasses.replace(
        _sheet("BAN 2"), formulas=[dashfile.Formula("n", "a", "b", "draft", "", {})]
    )
    d = _dashboard(sheets=[_sheet("BAN 1"), draft])
    assert results.pending(d, None, {M: "a1"}, {M: "m1"}) == ["BAN 1"]
    text = results.status_text(d, None, {M: "a1"}, {M: "m1"})
    assert "waiting on formula confirmation: BAN 2" in text


def test_an_old_entry_with_no_rules_fingerprint_stays_current_without_rules():
    d = _dashboard()
    result = {"entries": _entries(d, _run())}
    del result["entries"]["BAN 1"]["rules_fingerprint"]
    assert results.pending(d, result, {M: "a1"}, {M: "m1"}) == []


def test_removing_a_rule_makes_its_sheets_entry_pending():
    d = _dashboard()
    d.rules = [_rule()]
    result = {"entries": _entries(d, _run())}
    d.rules = []
    assert results.pending(d, result, {M: "a1"}, {M: "m1"}) == ["BAN 1"]
