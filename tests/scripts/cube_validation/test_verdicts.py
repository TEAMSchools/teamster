import dataclasses
import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

# trunk-ignore(pyright/reportAttributeAccessIssue): conftest.py registers cube_validation
from cube_validation import cli, formula, sort, verdicts

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation.config import (
    ColumnPair,
    Comparison,
    Decision,
    RowSpec,
    ViewConfig,
)

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation.decisions import Applied

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation.moment import Build

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation.reconcile import CellDiff, Gap, Group

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation.report import RunResult

from .test_cli import (  # noqa: F401 (`fakes` is a fixture the tests use)
    TASKS,
    YML,
    _answer,
    _approved,
    _comment,
    _file,
    _latest_run,
    _miami_differs,
    _record,
    _saved_fingerprints,
    _sorted_items,
    _with_decision,
    fakes,
)

BUILD = Build(
    start=datetime(2026, 10, 22, 20, 30, tzinfo=timezone.utc),
    end=datetime(2026, 10, 22, 20, 44, tzinfo=timezone.utc),
    job_id="j",
)
GID = "1209876543210123"


def _comparison(cid, measure="m", dims=("d",), confirmed=True, rows=None):
    return Comparison(
        id=cid,
        measure=measure,
        confirmed=confirmed,
        dims=[ColumnPair(f"dash_{d}", d) for d in dims],
        rows=rows,
    )


def _cfg(*comparisons, decisions=()):
    return ViewConfig(
        view="v",
        fact="kipptaf_marts.fct_f",
        comparisons=list(comparisons),
        decisions=list(decisions),
    )


def _decision(did, cid, call, **kw):
    return Decision(id=did, comparison=cid, call=call, reason="r", **kw)


def _group(cid, value="x"):
    return Group(cid, (("d", value),), "dashboard_only", 30, 12)


def _run(applied=None, **kw):
    return RunResult(
        view="v", moment=BUILD, measures=[], applied=applied or Applied(), **kw
    )


def _item(source, suggestion="investigate", **kw):
    return {
        "id": "i",
        "kind": "group",
        "comparison": source.comparison_id,
        "key": sort.open_key(source),
        "suggestion": suggestion,
        **kw,
    }


# --- what a call says about Cube ---------------------------------------------


@pytest.mark.parametrize("call", ["deliberate", "fix_dashboard"])
def test_a_call_that_leaves_cube_correct_passes(call):
    assert verdicts.call_failure(call) == ""


@pytest.mark.parametrize("call", ["fix_cube", "fix_source", "domain_owner"])
def test_any_other_call_fails_and_says_which(call):
    assert call in verdicts.call_failure(call)


# --- comparison outcomes ------------------------------------------------------


def test_a_comparison_with_nothing_differing_passes():
    assert verdicts.outcomes(_cfg(_comparison("a")), _run(), {}) == {"a": ("pass", "")}


def test_an_open_group_no_decision_settles_fails():
    g = _group("a")
    run = _run(Applied(open=[g]))

    verdict, why = verdicts.outcomes(
        _cfg(_comparison("a")), run, {"items": [_item(g)]}
    )["a"]

    assert verdict == "fail" and "row group" in why


@pytest.mark.parametrize(
    "call,verdict",
    [
        ("deliberate", "pass"),
        ("fix_dashboard", "pass"),
        ("fix_cube", "fail"),
        ("fix_source", "fail"),
        ("domain_owner", "fail"),
    ],
)
def test_a_group_closed_by_a_decision_takes_its_call(call, verdict):
    g = _group("a")
    d = _decision("x", "a", call, group={"column": "d", "values": ["x"]})
    run = _run(Applied(quiet=[(d, g)]))

    out = verdicts.outcomes(_cfg(_comparison("a"), decisions=[d]), run, {})

    assert out["a"][0] == verdict


@pytest.mark.parametrize("call,verdict", [("deliberate", "pass"), ("fix_cube", "fail")])
def test_an_explained_group_takes_its_cause_decisions_calls(call, verdict):
    g = _group("a")
    d = _decision("c", "a", call, cause={"side": "cube", "label": "l"})
    item = _item(
        g,
        "cause",
        cause=[{"side": "cube", "label": "l"}],
        explanation={"kind": "query", "fingerprint": "f"},
        decisions={"cube: l": "c"},
        decided=True,
    )
    run = _run(Applied(open=[g]))

    out = verdicts.outcomes(
        _cfg(_comparison("a"), decisions=[d]), run, {"items": [item]}
    )

    assert out["a"][0] == verdict


def test_an_explained_group_a_cause_lacks_a_decision_for_fails():
    g = _group("a")
    item = _item(
        g,
        "cause",
        cause=[{"side": "cube", "label": "l"}],
        explanation={"kind": "query", "fingerprint": "f"},
        decisions={"cube: l": None},
        decided=False,
    )

    out = verdicts.outcomes(
        _cfg(_comparison("a")), _run(Applied(open=[g])), {"items": [item]}
    )

    assert out["a"][0] == "fail"


def test_a_formula_difference_fails_open_and_takes_its_decisions_call():
    diff = CellDiff("a", {"differs": 2}, kind="formula")
    d = _decision("f", "a", "fix_dashboard", formula=True)

    assert (
        verdicts.outcomes(_cfg(_comparison("a")), _run(Applied(open_cells=[diff])), {})[
            "a"
        ][0]
        == "fail"
    )
    assert verdicts.outcomes(
        _cfg(_comparison("a"), decisions=[d]),
        _run(Applied(quiet_cells=[(d, diff)])),
        {},
    )["a"] == ("pass", "")


ROWS = RowSpec(grain=[ColumnPair("student", "lea")], values=[ColumnPair("v", "val")])


def _cells_run(groups, quiet=()):
    diff = CellDiff("a", {"differs": 1})
    cell = {
        "comparison": "a",
        "cut": "{}",
        "key": "k",
        "dims": [["d", "x"]],
        "kind": "cells",
    }
    return _run(
        Applied(open=list(groups), quiet=list(quiet), open_cells=[diff]),
        diff_cells=[cell],
    ), diff


def test_a_cell_set_its_row_groups_hold_is_theirs_to_settle():
    g = Group("a", (("d", "x"),), "dashboard_only", 3, 3, cut_rows=(("{}", 0, 3),))
    d = _decision("x", "a", "deliberate", group={"column": "d", "values": ["x"]})
    run, diff = _cells_run([], quiet=[(d, g)])
    cfg = _cfg(_comparison("a", rows=ROWS), decisions=[d])
    loaded = {"items": [_item(diff, kind="cells")]}

    assert verdicts.outcomes(cfg, run, loaded)["a"] == ("pass", "")


def test_a_cell_set_no_row_group_holds_fails():
    run, diff = _cells_run([])
    loaded = {"items": [_item(diff, kind="cells")]}

    verdict, why = verdicts.outcomes(_cfg(_comparison("a")), run, loaded)["a"]

    assert verdict == "fail" and "cell" in why


def test_a_cell_set_the_sort_marks_decided_is_covered():
    run, diff = _cells_run([])
    loaded = {
        "items": [
            _item(
                diff,
                "cause",
                kind="cells",
                explanation={"kind": "cells", "groups": []},
                decided=True,
            )
        ]
    }

    assert verdicts.outcomes(_cfg(_comparison("a")), run, loaded)["a"] == ("pass", "")


def _settled_cells(sort_decided, not_compared):
    """A cell set whose only group is decided `deliberate`, and the formula
    check's cells left to coverage, by reason."""
    g = Group("a", (("d", "x"),), "dashboard_only", 3, 3, cut_rows=(("{}", 0, 3),))
    d = _decision("x", "a", "deliberate", group={"column": "d", "values": ["x"]})
    run, diff = _cells_run([], quiet=[(d, g)])
    cfg = _cfg(_comparison("a", rows=ROWS), decisions=[d])
    extra = (
        {"explanation": {"kind": "cells", "groups": []}, "decided": True}
        if sort_decided
        else {}
    )
    pile = "cause" if sort_decided else "investigate"
    loaded = {
        "items": [_item(diff, pile, kind="cells", **extra)],
        "formulas_not_compared": {"a": not_compared},
    }
    return verdicts.outcomes(cfg, run, loaded)["a"]


@pytest.mark.parametrize("sort_decided", [False, True])
@pytest.mark.parametrize(
    "reason", [formula.REWRITE_DIFFERS, formula.FANS_OUT, formula.ROWS_BYPASSED]
)
def test_a_cell_set_the_formula_check_could_not_compare_fails(sort_decided, reason):
    # Its groups are settled, but its cells may still differ on matched rows.
    assert _settled_cells(sort_decided, {reason: 1, formula.NO_ROWS: 2}) == (
        "fail",
        "cells the formula check left to coverage",
    )


@pytest.mark.parametrize("sort_decided", [False, True])
def test_a_cell_set_with_no_matched_rows_is_settled_by_its_groups(sort_decided):
    # No row both sides hold: its unmatched rows, which its groups cover, are
    # all of its difference.
    assert _settled_cells(sort_decided, {formula.NO_ROWS: 2}) == ("pass", "")


def test_a_missing_cut_fails_its_comparisons_until_decided():
    gap = Gap("cut", "Team", ("s",), ("a",))
    cfg = _cfg(_comparison("a"), _comparison("b"))

    out = verdicts.outcomes(cfg, _run(Applied(open_gaps=[gap])), {})
    assert out["a"][0] == "fail" and out["b"] == ("pass", "")

    d = Decision(
        id="g", comparison="", call="deliberate", reason="r", missing_cut="Team"
    )
    out = verdicts.outcomes(cfg, _run(Applied(quiet_gaps=[(d, gap)])), {})
    assert out["a"] == ("pass", "")


def test_a_comparison_not_compared_or_unconfirmed_has_no_outcome():
    cfg = _cfg(_comparison("a"), _comparison("b"), _comparison("c", confirmed=False))
    run = _run(skipped=[{"comparison": "a", "why": "no export"}])

    out = verdicts.outcomes(cfg, run, {"stale": {"b": "stale"}})

    assert out == {}


# --- members -----------------------------------------------------------------


def test_a_comparison_covers_its_measure_dims_and_row_columns():
    c = _comparison("a", measure="m", dims=("d", "other.e"), rows=ROWS)

    assert verdicts.comparison_members("v", c) == [
        "v.m",
        "v.d",
        "other.e",
        "v.lea",
        "v.val",
    ]


def test_a_member_passes_only_when_every_comparison_covering_it_passes():
    cfg = _cfg(
        _comparison("a", measure="m", dims=("d",)),
        _comparison("b", measure="m", dims=("e",)),
        _comparison("c", measure="n", dims=("d",)),
    )

    out = verdicts.member_verdicts(
        cfg, {"a": ("pass", ""), "b": ("fail", "decided fix_cube")}
    )

    assert out == {
        "v.m": {"verdict": "fail", "comparisons": ["b"], "why": "b: decided fix_cube"},
        "v.d": {"verdict": "pass", "comparisons": ["a"]},
        "v.e": {"verdict": "fail", "comparisons": ["b"], "why": "b: decided fix_cube"},
    }
    # `c` has no outcome, so `v.n` is not covered.


# --- written by the commands ---------------------------------------------------


def _verdicts_file(tmp_path):
    return tmp_path / "cache" / "v" / "verdicts.json"


def _sort(path):
    assert cli.main(["sort", str(path), "--no-trace", "--no-explanations"]) == 0


MEMBERS = [
    "v.avg_daily_attendance",
    "v.regions_region_name",
    "v.lea_student_identifier",
    "v.attendance_date",
    "v.attendance_value",
]


@pytest.mark.usefixtures("fakes")
def test_sort_writes_the_files_verdicts_in_its_keys_folder(tmp_path):
    path = _file(tmp_path, YML + f"asana_dashboard: '{GID}'\n")
    assert cli.main(["compare", str(path)]) == 0
    assert not _verdicts_file(tmp_path).exists()

    _sort(path)

    written = json.loads(_verdicts_file(tmp_path).read_text())
    assert written["key"] == "v" and written["view"] == "v"
    assert written["asana_dashboard"] == GID
    assert written["moment"] == _latest_run(tmp_path).parent.name
    assert written["written_at"].endswith("+00:00")
    assert list(written["members"]) == MEMBERS
    # The Miami group is still in `investigate`.
    assert {m["verdict"] for m in written["members"].values()} == {"fail"}
    assert written["members"]["v.avg_daily_attendance"]["comparisons"] == ["ada-region"]


@pytest.mark.usefixtures("fakes")
def test_reapply_rewrites_the_verdicts_when_a_decision_changes_them(tmp_path):
    path = _file(tmp_path)
    assert cli.main(["compare", str(path)]) == 0
    _sort(path)
    assert json.loads(_verdicts_file(tmp_path).read_text())["asana_dashboard"] is None

    fp = _saved_fingerprints(tmp_path)
    path = _file(
        tmp_path,
        YML
        + f"""\
decisions:
  - id: whole
    comparison: ada-region
    all_groups: true
    call: deliberate
    reason: The dashboard keeps rows the fact drops.
    fingerprints: {{ cube: {fp["cube"]}, dashboard: {fp["dashboard"]} }}
""",
    )
    assert cli.main(["reapply", str(path)]) == 0
    members = json.loads(_verdicts_file(tmp_path).read_text())["members"]
    assert {m["verdict"] for m in members.values()} == {"pass"}

    # The decision deleted, the Miami group is open again.
    path = _file(tmp_path)
    assert cli.main(["reapply", str(path)]) == 0
    members = json.loads(_verdicts_file(tmp_path).read_text())["members"]
    assert members["v.avg_daily_attendance"] == {
        "verdict": "fail",
        "comparisons": ["ada-region"],
        "why": "ada-region: row group not decided",
    }


@pytest.mark.usefixtures("fakes")
def test_decide_rewrites_the_verdicts(tmp_path):
    path = _file(tmp_path)
    assert cli.main(["compare", str(path)]) == 0
    _sort(path)
    approved = _approved(
        tmp_path,
        [
            {
                "id": "whole",
                "comparison": "ada-region",
                "call": "deliberate",
                "reason": "The dashboard keeps rows the fact drops.",
            }
        ],
    )

    assert cli.main(["decide", str(path), str(approved)]) == 0

    members = json.loads(_verdicts_file(tmp_path).read_text())["members"]
    assert {m["verdict"] for m in members.values()} == {"pass"}


@pytest.mark.usefixtures("fakes")
def test_no_verdicts_are_written_for_a_stale_or_missing_sort(tmp_path, capsys):
    path = _file(tmp_path)
    assert cli.main(["compare", str(path)]) == 0
    assert cli.main(["reapply", str(path)]) == 0
    assert "verdicts not written" in capsys.readouterr().err
    assert not _verdicts_file(tmp_path).exists()

    _sort(path)
    before = _verdicts_file(tmp_path).read_text()
    sorted_ = _latest_run(tmp_path).parent / "sort.json"
    loaded = json.loads(sorted_.read_text())
    loaded["moment"]["end"] = "2026-01-01T00:00:00+00:00"
    sorted_.write_text(json.dumps(loaded))

    assert cli.main(["reapply", str(path)]) == 0

    assert "verdicts not written" in capsys.readouterr().err
    assert _verdicts_file(tmp_path).read_text() == before


def test_record_answers_rewrites_the_verdicts(tmp_path, request):
    deps = request.getfixturevalue("fakes")
    # The Miami group is decided; its cells still differ on matched rows, so
    # the comparison's formula difference is the open item.
    _miami_differs(deps, tmp_path)
    path = _with_decision(
        _saved_fingerprints(tmp_path), tmp_path, call="deliberate", text=YML + TASKS
    )
    assert cli.main(["reapply", str(path)]) == 0
    deps.bq.formula = {
        "dashboard": [{"region": "Newark", "value": 0.9123},
                      {"region": "Miami", "value": 0.6}],
        "cube": [{"regions_region_name": "Newark", "value": 0.91234},
                 {"regions_region_name": "Miami", "value": 0.95}],
    }  # fmt: skip
    assert "ada-region:formula" in _sorted_items(path, tmp_path)
    approved = _approved(tmp_path, [{"id": "which-rate", "call": "domain_owner",
                                     "reason": "Which rate is right?",
                                     "item": "ada-region:formula"}])  # fmt: skip
    assert cli.main(["decide", str(path), str(approved)]) == 0
    members = json.loads(_verdicts_file(tmp_path).read_text())["members"]
    assert members["v.avg_daily_attendance"]["why"] == (
        "ada-region: decided domain_owner"
    )

    comment = _comment(
        tmp_path, [_answer(["which-rate"], "fix_dashboard", "the sheet rounds early")]
    )
    assert _record([path], comment, "--yes") == 0

    members = json.loads(_verdicts_file(tmp_path).read_text())["members"]
    assert {m["verdict"] for m in members.values()} == {"pass"}


def _asana_sync():
    script = Path(__file__).resolve().parents[3] / "scripts" / "asana_sync.py"
    spec = importlib.util.spec_from_file_location("asana_sync_contract", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["asana_sync_contract"] = module
    spec.loader.exec_module(module)
    return module


def test_the_asana_sync_reads_what_build_writes(tmp_path):
    cfg = dataclasses.replace(
        _cfg(
            _comparison("a", measure="m", dims=("d",)),
            _comparison("b", measure="n", dims=("d",)),
        ),
        asana_dashboard=GID,
    )
    run = _run(Applied(open=[_group("b")]))
    written = verdicts.build(cfg, run, {"items": [_item(_group("b"))]}, BUILD.end)
    folder = tmp_path / written["key"]
    folder.mkdir()
    (folder / verdicts.FILE).write_text(json.dumps(written))
    sync = _asana_sync()

    by_dash, unlinked, malformed, stale = sync.read_verdicts(tmp_path)

    assert (unlinked, malformed, stale) == ([], [], [])
    assert sync.want_validated({"v.m"}, [GID], by_dash) == (True, [])
    assert sync.want_validated({"m", "d"}, [GID], by_dash) == (False, [(GID, ["d"])])
    assert sync.want_validated({"v.n"}, [GID], by_dash) == (False, [(GID, ["v.n"])])
