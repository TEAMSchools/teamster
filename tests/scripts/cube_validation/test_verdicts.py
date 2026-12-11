import contextlib
import dataclasses
import importlib.util
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

# trunk-ignore-begin(pyright/reportAttributeAccessIssue): conftest.py registers cube_validation
from cube_validation import (
    cli,
    formula,
    latest,
    local_main,
    pipeline,
    sheet_coverage,
    sort,
    verdicts,
)

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation.config import (
    ColumnPair,
    Comparison,
    Decision,
    RowSpec,
    ViewConfig,
    load_view_config,
    with_fact_dataset,
)

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation.decisions import Applied

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation.moment import Build

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation.reconcile import FORMULA_CHECK, CellDiff, Gap, Group

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation.report import RunResult

from .test_cli import (  # noqa: F401 (`fakes` is a fixture the tests use)
    DEV,
    LATER,
    TASKS,
    YML,
    _answer,
    _approved,
    _comment,
    _file,
    _formula_runs,
    _four,
    _latest_run,
    _miami_differs,
    _record,
    _saved_fingerprints,
    _sorted_items,
    _with_decision,
    fakes,
)

# trunk-ignore-end(pyright/reportAttributeAccessIssue)


BUILD = Build(
    start=datetime(2026, 10, 22, 20, 30, tzinfo=timezone.utc),
    end=datetime(2026, 10, 22, 20, 44, tzinfo=timezone.utc),
    job_id="j",
)
NOW = "2026-12-11T00:00:00Z"
GID = "1209876543210123"
# Read before `_fake_cube_is_production` patches it.
REAL_PRODUCTION_HOST = getattr(verdicts, "PRODUCTION_CUBE_HOST", None)


@pytest.fixture(autouse=True)
def _fake_cube_is_production(monkeypatch):
    """The fakes' Cube (`CUBE_REST_URL` http://cube.test) stands in for production."""
    monkeypatch.setattr(verdicts, "PRODUCTION_CUBE_HOST", "cube.test", raising=False)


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


OWN = _cfg(_comparison("a"))
TREE = "t" * 40
LOCAL_SOURCE = {"commit": "c" * 40, "tree": TREE}


def _decision(did, cid, call, **kw):
    return Decision(id=did, comparison=cid, call=call, reason="r", **kw)


def _group(cid, value="x"):
    return Group(cid, (("d", value),), "dashboard_only", 30, 12)


def _run(applied=None, **kw):
    # `OWN`'s production facts, recorded, unless a test says otherwise.
    kw = {"fact": OWN.fact, "also_facts": [], **kw}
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


def test_a_comparison_covers_its_measure_and_its_dims_filters_and_row_columns():
    c = dataclasses.replace(
        _comparison("a", measure="m", dims=("d", "other.e"), rows=ROWS),
        filters={
            "Year": ColumnPair("year", "f_year"),
            "School": ColumnPair("school", "f_school"),
            "Unused": ColumnPair("unused", "f_unused"),
        },
        defaults={"Year": "2026"},
        cuts=[{}, {"School": "A"}],
    )

    # A filter no default or cut sets is not applied, so it covers nothing.
    assert verdicts.comparison_roles("v", c) == {
        "v.m": "measure",
        "v.d": "dimension",
        "other.e": "dimension",
        "v.f_year": "dimension",
        "v.f_school": "dimension",
        "v.lea": "dimension",
        "v.val": "measure",
    }


def _member(verdict, role, comparisons, why=""):
    return {"verdict": verdict, "role": role, "comparisons": comparisons, "why": why}


FIX_CUBE = ("fail", "decided fix_cube")


def test_a_failing_comparison_fails_its_measure_and_not_its_dimensions():
    cfg = _cfg(_comparison("a", measure="m", dims=("d",)))

    out = verdicts.member_verdicts(cfg, {"a": FIX_CUBE})

    # `v.d` is only in a failing comparison: no verdict.
    assert out == {"v.m": _member("fail", "measure", ["a"], "a: decided fix_cube")}


def test_a_measure_fails_when_any_comparison_covering_it_fails():
    cfg = _cfg(
        _comparison("a", measure="m", dims=("d",)),
        _comparison("b", measure="m", dims=("e",)),
    )

    out = verdicts.member_verdicts(cfg, {"a": ("pass", ""), "b": FIX_CUBE})

    assert out["v.m"] == _member("fail", "measure", ["b"], "b: decided fix_cube")


def test_a_dimension_passes_when_one_comparison_covering_it_passes():
    cfg = _cfg(
        _comparison("a", measure="m", dims=("d",)),
        _comparison("b", measure="n", dims=("d",)),
        _comparison("c", measure="p", dims=("d",)),
    )

    out = verdicts.member_verdicts(cfg, {"a": FIX_CUBE, "b": ("pass", "")})

    assert out == {
        "v.m": _member("fail", "measure", ["a"], "a: decided fix_cube"),
        "v.n": _member("pass", "measure", ["b"]),
        "v.d": _member("pass", "dimension", ["b"]),
    }
    # `c` has no outcome, so `v.p` is not covered.


def test_a_row_value_its_comparison_fails_on_fails_though_a_dim_elsewhere():
    # `x`'s values differ in `a`; `b` only cuts by it.
    a = _comparison(
        "a",
        measure="m",
        dims=(),
        rows=RowSpec(grain=[ColumnPair("s", "lea")], values=[ColumnPair("v", "x")]),
    )
    b = _comparison("b", measure="n", dims=("x",))

    out = verdicts.member_verdicts(_cfg(a, b), {"a": FIX_CUBE, "b": ("pass", "")})

    assert out["v.x"] == _member("fail", "measure", ["a"], "a: decided fix_cube")


def test_a_validation_file_reading_a_dev_build_is_not_production():
    prod = _cfg(_comparison("a"))
    dev = dataclasses.replace(prod, fact="zz_x_kipptaf_marts.fct_f")
    dev_also = dataclasses.replace(prod, also_facts=["zz_x_kipptaf_marts.fct_g"])

    assert verdicts.from_production(prod, prod)
    assert not verdicts.from_production(dev, dev)
    assert not verdicts.from_production(dev_also, dev_also)


def test_the_production_cube_host_is_the_asana_syncs():
    assert REAL_PRODUCTION_HOST == _asana_sync().PRODUCTION_CUBE_HOST


# --- a local run of main's Cube source -----------------------------------------


def test_local_run_with_main_tree_passes():
    run = _run(cube_host="localhost:4123", cube_source=LOCAL_SOURCE)
    assert verdicts.not_production(run, OWN, main_tree=lambda: TREE) == ""


def test_local_run_passes_when_main_moved_but_tree_did_not():
    run = _run(
        cube_host="localhost:4123",
        cube_source={"commit": "old" + "c" * 37, "tree": TREE},
    )
    assert verdicts.not_production(run, OWN, main_tree=lambda: TREE) == ""


def test_local_run_refuses_when_main_tree_changed():
    run = _run(cube_host="localhost:4123", cube_source=LOCAL_SOURCE)
    why = verdicts.not_production(run, OWN, main_tree=lambda: "u" * 40)
    assert "src/cube changed" in why


def test_local_run_without_cube_source_refuses():
    run = _run(cube_host="localhost:4000", cube_source=None)
    why = verdicts.not_production(run, OWN, main_tree=lambda: TREE)
    assert why == (
        "they are written only from runs against production Cube, and this one "
        "ran against localhost:4000; run compare with --local-main to write "
        "verdicts without Cube Cloud"
    )


def test_local_run_without_main_tree_refuses():
    run = _run(cube_host="localhost:4123", cube_source=LOCAL_SOURCE)
    assert "localhost:4123" in verdicts.not_production(run, OWN)


def test_production_run_ignores_main_tree():
    run = _run(cube_host="cube.test", cube_source=None)
    assert verdicts.not_production(run, OWN, main_tree=lambda: 1 / 0) == ""


def test_local_run_of_main_still_needs_production_facts():
    run = _run(
        cube_host="localhost:4123",
        cube_source=LOCAL_SOURCE,
        fact="zz_x_kipptaf_marts.fct_f",
    )
    why = verdicts.not_production(run, OWN, main_tree=lambda: TREE)
    assert "only from production runs" in why


def test_local_run_whose_main_tree_cannot_be_read_says_why():
    def refuse():
        raise pipeline.Refusal("git fetch origin main failed: offline")

    run = _run(cube_host="localhost:4123", cube_source=LOCAL_SOURCE)
    why = verdicts.not_production(run, OWN, main_tree=refuse)
    assert "git fetch origin main failed: offline" in why


def test_main_tree_of_reads_main_once_per_memo(tmp_path, monkeypatch):
    fetched = []

    def main_tree(repo):
        fetched.append(repo)
        return TREE

    monkeypatch.setattr(local_main, "repo_root", lambda base: tmp_path)
    monkeypatch.setattr(local_main, "main_tree", main_tree)
    known: dict = {}
    first = verdicts.main_tree_of(tmp_path / "a", known)
    second = verdicts.main_tree_of(tmp_path / "b", known)

    assert first() == second() == first() == TREE
    assert fetched == [tmp_path]
    # A new command's memo reads main again.
    assert verdicts.main_tree_of(tmp_path, {})() == TREE
    assert fetched == [tmp_path, tmp_path]


def test_a_validation_file_in_no_repository_has_no_main_tree(tmp_path):
    run = _run(cube_host="localhost:4123", cube_source=LOCAL_SOURCE)
    why = verdicts.not_production(run, OWN, main_tree=verdicts.main_tree_of(tmp_path))
    assert "is in no git repository" in why


def test_a_member_in_both_roles_fails_only_when_its_measure_role_fails():
    # `m` is `a`'s measure and `b`'s dim; `d` the other way round.
    cfg = _cfg(
        _comparison("a", measure="m", dims=("d",)),
        _comparison("b", measure="d", dims=("m",)),
    )

    out = verdicts.member_verdicts(cfg, {"a": FIX_CUBE, "b": ("pass", "")})

    assert out == {
        "v.m": _member("fail", "measure", ["a"], "a: decided fix_cube"),
        "v.d": _member("pass", "measure", ["b"]),
    }


# --- written by the commands ---------------------------------------------------


def _verdicts_file(tmp_path):
    """The verdicts committed beside the validation file `_file` writes."""
    return tmp_path / "verdicts" / "v.json"


def _sort(path):
    assert cli.main(["sort", str(path), "--no-trace", "--no-explanations"]) == 0


# Every member `ada-region` covers, in the order the file lists them.
MEMBERS = [
    "v.attendance_date",
    "v.attendance_value",
    "v.avg_daily_attendance",
    "v.dates_academic_year",
    "v.lea_student_identifier",
    "v.regions_region_name",
]
REASON = "The dashboard keeps rows the fact drops."
MIAMI_OPEN = {
    member: {
        "verdict": "fail",
        "role": "measure",
        "comparisons": ["ada-region"],
        "why": "ada-region: row group not decided",
    }
    for member in ("v.attendance_value", "v.avg_daily_attendance")
}


@pytest.mark.usefixtures("fakes")
def test_sort_writes_the_verdicts_beside_the_validation_file(tmp_path):
    path = _file(tmp_path, YML + f"asana_dashboard: '{GID}'\n")
    assert cli.main(["compare", str(path)]) == 0
    assert not _verdicts_file(tmp_path).exists()

    _sort(path)

    text = _verdicts_file(tmp_path).read_text()
    written = json.loads(text)
    assert list(written) == [
        "key",
        "view",
        "asana_dashboard",
        "moment",
        "stale",
        "members",
        "sheets",
    ]
    assert written["sheets"] is None
    assert written["key"] == "v" and written["view"] == "v"
    assert written["asana_dashboard"] == GID
    assert written["moment"] == _latest_run(tmp_path).parent.name
    assert written["stale"] is False
    # The Miami group is still in `investigate`: the measure fails, and the
    # dims, in no passing comparison, have no verdict.
    assert written["members"] == MIAMI_OPEN
    # Shaped as the commit hook's prettier leaves it, so a rewrite with the
    # same verdicts is no diff.
    assert '"comparisons": ["ada-region"],' in text and text.endswith("}\n")
    # Never the local cache.
    assert not (tmp_path / "cache" / "v" / "verdicts.json").exists()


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
    reason: {REASON}
    fingerprints: {{ cube: {fp["cube"]}, dashboard: {fp["dashboard"]} }}
""",
    )
    assert cli.main(["reapply", str(path)]) == 0
    text = _verdicts_file(tmp_path).read_text()
    members = json.loads(text)["members"]
    assert list(members) == MEMBERS
    assert {m["verdict"] for m in members.values()} == {"pass"}
    assert members["v.regions_region_name"]["role"] == "dimension"
    # A decision's own words never reach the committed file.
    assert REASON not in text and "whole" not in text

    # The decision deleted, the Miami group is open again.
    path = _file(tmp_path)
    assert cli.main(["reapply", str(path)]) == 0
    assert json.loads(_verdicts_file(tmp_path).read_text())["members"] == MIAMI_OPEN


@pytest.mark.usefixtures("fakes")
def test_compare_marks_the_verdicts_stale_until_the_next_sort(tmp_path, capsys):
    path = _file(tmp_path)
    assert cli.main(["compare", str(path)]) == 0
    _sort(path)
    before = json.loads(_verdicts_file(tmp_path).read_text())

    assert cli.main(["compare", str(path), "--all"]) == 0

    after = json.loads(_verdicts_file(tmp_path).read_text())
    assert after["stale"] is True
    assert after["moment"] == _latest_run(tmp_path).parent.name
    assert after["members"] == before["members"]
    assert "until `sort`" in capsys.readouterr().err

    _sort(path)

    assert json.loads(_verdicts_file(tmp_path).read_text())["stale"] is False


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


def test_a_dev_build_run_leaves_the_committed_verdicts_untouched(
    tmp_path, capsys, request
):
    deps = request.getfixturevalue("fakes")
    path = _file(tmp_path)
    assert cli.main(["compare", str(path)]) == 0
    _sort(path)
    before = _verdicts_file(tmp_path).read_text()
    deps.cube.dataset = DEV
    deps.bq.build = LATER
    capsys.readouterr()

    # A dev build's compare does not mark production's verdicts stale ...
    assert cli.main(["compare", str(path), "--fact-dataset", DEV]) == 0
    assert _verdicts_file(tmp_path).read_text() == before
    assert "only from production runs" in capsys.readouterr().err

    # ... and its sort writes none.
    dev_sort = ["sort", str(path), "--no-trace", "--no-explanations"]
    assert cli.main([*dev_sort, "--fact-dataset", DEV]) == 0
    assert _verdicts_file(tmp_path).read_text() == before
    assert "only from production runs" in capsys.readouterr().err


def test_a_run_against_another_cube_leaves_the_committed_verdicts_untouched(
    tmp_path, capsys, monkeypatch, request
):
    request.getfixturevalue("fakes")
    path = _file(tmp_path)
    assert cli.main(["compare", str(path)]) == 0
    _sort(path)
    before = _verdicts_file(tmp_path).read_text()
    # A builder's local Cube, its model not merged.
    monkeypatch.setenv("CUBE_REST_URL", "http://localhost:4000/cubejs-api/v1")
    capsys.readouterr()

    assert cli.main(["compare", str(path), "--all"]) == 0
    assert _verdicts_file(tmp_path).read_text() == before
    err = capsys.readouterr().err
    assert "only from runs against production Cube" in err
    assert "run compare with --local-main" in err

    _sort(path)
    assert _verdicts_file(tmp_path).read_text() == before
    assert "only from runs against production Cube" in capsys.readouterr().err


PRODUCTION_URL = "http://cube.test/cubejs-api/v1"
HAND_STARTED_URL = "http://localhost:4000/cubejs-api/v1"


def _sort_json(tmp_path):
    return _latest_run(tmp_path).parent / "sort.json"


def _decide_whole(path, tmp_path):
    approved = _approved(
        tmp_path,
        [{"id": "whole", "comparison": "ada-region", "call": "deliberate",
          "reason": "The dashboard keeps rows the fact drops."}],
    )  # fmt: skip
    assert cli.main(["decide", str(path), str(approved)]) == 0


def test_a_production_run_sorted_on_a_hand_started_cube_writes_no_verdicts(
    tmp_path, capsys, monkeypatch, request
):
    request.getfixturevalue("fakes")
    path = _file(tmp_path)
    assert cli.main(["compare", str(path)]) == 0
    monkeypatch.setenv("CUBE_REST_URL", HAND_STARTED_URL)
    capsys.readouterr()

    # Not refused up front: a production run may be sorted with --local-main.
    _sort(path)
    assert json.loads(_sort_json(tmp_path).read_text())["sorted_on"] == {
        "cube_host": "localhost:4000",
        "tree": None,
    }
    monkeypatch.setenv("CUBE_REST_URL", PRODUCTION_URL)
    _decide_whole(path, tmp_path)

    err = capsys.readouterr().err
    why = "this sort queried localhost:4000, not production Cube"
    assert err.count(f"verdicts left as they are: {why}") == 2
    assert not _verdicts_file(tmp_path).exists()


@pytest.mark.usefixtures("fakes")
def test_a_production_run_sorted_on_production_writes_the_verdicts(tmp_path):
    path = _file(tmp_path)
    assert cli.main(["compare", str(path)]) == 0
    _sort(path)
    assert json.loads(_sort_json(tmp_path).read_text())["sorted_on"] == {
        "cube_host": "cube.test",
        "tree": None,
    }
    _verdicts_file(tmp_path).unlink()

    _decide_whole(path, tmp_path)

    members = json.loads(_verdicts_file(tmp_path).read_text())["members"]
    assert {m["verdict"] for m in members.values()} == {"pass"}


@pytest.mark.usefixtures("fakes")
def test_a_production_runs_sort_from_an_older_validator_still_writes(tmp_path):
    path = _file(tmp_path)
    assert cli.main(["compare", str(path)]) == 0
    _sort(path)
    sorted_ = _sort_json(tmp_path)
    loaded = json.loads(sorted_.read_text())
    del loaded["sorted_on"]
    sorted_.write_text(json.dumps(loaded))
    before = _verdicts_file(tmp_path).read_text()
    _verdicts_file(tmp_path).unlink()

    assert cli.main(["reapply", str(path)]) == 0

    assert _verdicts_file(tmp_path).read_text() == before


def _formula_differs(fx, tmp_path, path=None):
    """A production run whose Miami cells still differ on matched rows, so
    each sort's formula check files them and composes the run again."""
    path = _miami_differs(fx, tmp_path, path)
    fx.bq.formula = {
        "dashboard": [{"region": "Newark", "value": 0.9123},
                      {"region": "Miami", "value": 0.6}],
        "cube": [{"regions_region_name": "Newark", "value": 0.91234},
                 {"regions_region_name": "Miami", "value": 0.95}],
    }  # fmt: skip
    return path


def _kept_check(tmp_path) -> dict:
    """The formula check kept beside ada-region's latest result; {} for none."""
    held = latest.folder(tmp_path / "cache" / "v", "kipptaf_marts.fct_f")
    data = latest.read_all(held, "kipptaf_marts.fct_f")["ada-region"].data
    return data.get("formula_check") or {}


def test_a_production_run_sorted_on_a_hand_started_cube_keeps_nothing(
    tmp_path, monkeypatch, request
):
    fx = request.getfixturevalue("fakes")
    path = _formula_differs(fx, tmp_path)
    run_json = _latest_run(tmp_path)
    before = run_json.read_bytes()
    monkeypatch.setenv("CUBE_REST_URL", HAND_STARTED_URL)
    since = len(fx.bq.log)

    _sort(path)

    # The check ran and its cells reach the sort's own output, but neither
    # the run nor the latest results keep anything from that Cube.
    assert len(_formula_runs(fx.bq, since)) == 4
    items = json.loads(_sort_json(tmp_path).read_text())["items"]
    assert "ada-region:formula" in {i["id"] for i in items}
    assert run_json.read_bytes() == before
    assert _kept_check(tmp_path) == {}

    # A later production sort checks again rather than reuse anything.
    monkeypatch.setenv("CUBE_REST_URL", PRODUCTION_URL)
    since = len(fx.bq.log)
    _sort(path)
    assert len(_formula_runs(fx.bq, since)) == 4
    assert run_json.read_bytes() != before
    assert _kept_check(tmp_path)["computed_on"] == {
        "cube_host": "cube.test",
        "tree": None,
    }


def _check_filed(tmp_path) -> list:
    """The cells run.json files as formula on the formula check's word."""
    cells = json.loads(_latest_run(tmp_path).read_text())["diff_cells"]
    return [c for c in cells if c.get("origin") == FORMULA_CHECK]


@pytest.mark.parametrize(
    "on",
    [
        None,  # kept before checks recorded their Cube
        {"cube_host": "localhost:4000", "tree": None},
    ],
)
def test_a_production_sort_runs_again_a_check_that_cannot_vouch(
    tmp_path, monkeypatch, request, on
):
    fx = request.getfixturevalue("fakes")
    path = _formula_differs(fx, tmp_path)
    _sort(path)
    assert len(_check_filed(tmp_path)) == 2
    # The kept check, and the cells run.json files from it, now come from a
    # Cube that may not vouch for this run.
    held = latest.folder(tmp_path / "cache" / "v", "kipptaf_marts.fct_f")
    check = {k: v for k, v in _kept_check(tmp_path).items() if k != "computed_on"}
    latest.add_formula_check(
        held, "ada-region", check if on is None else {**check, "computed_on": on}
    )

    since = len(fx.bq.log)

    _sort(path)

    # It does not stand, so the sort dropped it, composed the run again
    # without its cells and checked them again on production Cube: the cells
    # filed now are that check's.
    assert len(_formula_runs(fx.bq, since)) == 4
    assert _kept_check(tmp_path)["computed_on"] == {
        "cube_host": "cube.test",
        "tree": None,
    }
    assert len(_check_filed(tmp_path)) == 2


NEW_TREE = "u" * 40


def _local_main_at(monkeypatch, real, tree):
    """Commands from here on query a local server of main's Cube source at
    `tree`, which is main's."""

    @contextlib.contextmanager
    def serving(args, known=None, check=None):
        if check is not None:
            check(tree)
        with real(args, known) as (cube, host, _):
            yield cube, host, {"commit": "c" * 40, "tree": tree}

    monkeypatch.setattr(cli, "_cube_session", serving)
    monkeypatch.setenv("CUBE_REST_URL", "http://localhost:4123/cubejs-api/v1")
    monkeypatch.setattr(local_main, "main_tree", lambda repo: tree)


@pytest.mark.parametrize("again", ["production", "local-main"])
def test_a_formula_check_on_a_tree_main_left_clears_on_one_sort(
    tmp_path, monkeypatch, request, capsys, again
):
    fx = request.getfixturevalue("fakes")
    _in_a_repo(tmp_path)
    path = _formula_differs(fx, tmp_path)
    real = cli._cube_session
    _local_main(monkeypatch, TREE)
    _sort(path)
    assert _kept_check(tmp_path)["computed_on"]["tree"] == TREE
    assert len(_check_filed(tmp_path)) == 2
    assert _verdicts_file(tmp_path).exists()

    # Main's src/cube moves on: the sort, and the cells its check filed,
    # are of tree TREE, so a write refuses.
    monkeypatch.setattr(cli, "_cube_session", real)
    monkeypatch.setenv("CUBE_REST_URL", PRODUCTION_URL)
    monkeypatch.setattr(local_main, "main_tree", lambda repo: NEW_TREE)
    _verdicts_file(tmp_path).unlink()
    capsys.readouterr()
    assert cli.main(["reapply", str(path)]) == 0
    err = capsys.readouterr().err
    assert "verdicts left as they are" in err and "sort again" in err
    assert not _verdicts_file(tmp_path).exists()
    cfg = load_view_config(path)
    run, run_json = verdicts.results.latest_run(cfg, tmp_path / "cache")
    why = verdicts.formula_checked_elsewhere(
        cfg, run, run_json, tmp_path / "cache", main_tree=lambda: NEW_TREE
    )
    assert why == verdicts.FORMULA_MAIN_MOVED
    assert why.endswith("sort again against production Cube or with --local-main")

    # One sort, as the reason says, clears it.
    if again == "local-main":
        _local_main_at(monkeypatch, real, NEW_TREE)
    since = len(fx.bq.log)
    _sort(path)

    assert len(_formula_runs(fx.bq, since)) == 4
    assert _kept_check(tmp_path)["computed_on"] == (
        {"cube_host": "cube.test", "tree": None}
        if again == "production"
        else {"cube_host": "localhost:4123", "tree": NEW_TREE}
    )
    assert len(_check_filed(tmp_path)) == 2
    assert "verdicts left as they are" not in capsys.readouterr().err
    assert _verdicts_file(tmp_path).exists()


def test_sort_comparison_drops_and_runs_again_only_its_own_check(
    tmp_path, monkeypatch, request, capsys
):
    fx = request.getfixturevalue("fakes")
    _in_a_repo(tmp_path)
    path = _formula_differs(fx, tmp_path, _four(tmp_path))
    real = cli._cube_session
    _local_main(monkeypatch, TREE)
    _sort(path)
    held = latest.folder(tmp_path / "cache" / "v", "kipptaf_marts.fct_f")

    def trees() -> dict:
        return {
            cid: r.data["formula_check"]["computed_on"]["tree"]
            for cid, r in latest.read_all(held, "kipptaf_marts.fct_f").items()
        }

    assert set(trees().values()) == {TREE}
    monkeypatch.setattr(cli, "_cube_session", real)
    monkeypatch.setenv("CUBE_REST_URL", PRODUCTION_URL)
    monkeypatch.setattr(local_main, "main_tree", lambda repo: NEW_TREE)
    capsys.readouterr()
    since = len(fx.bq.log)

    argv = ["sort", str(path), "--no-trace", "--no-explanations"]
    assert cli.main([*argv, "--comparison", "ada-region-2"]) == 0

    # Only the comparison sorted drops its check, and it runs again; the
    # others' stay for the sort that covers them, and the write refuses.
    out, err = capsys.readouterr()
    assert "Formula check of ada-region-2: dropped" in out
    assert len(_formula_runs(fx.bq, since)) == 4
    assert trees() == {
        "ada-region-1": TREE, "ada-region-2": None,
        "ada-region-3": TREE, "ada-region-4": TREE,
    }  # fmt: skip
    assert f"verdicts left as they are: {verdicts.FORMULA_MAIN_MOVED}" in err

    since = len(fx.bq.log)
    _sort(path)
    assert len(_formula_runs(fx.bq, since)) == 12
    assert set(trees().values()) == {None}
    assert "verdicts left as they are" not in capsys.readouterr().err
    assert _verdicts_file(tmp_path).exists()


def test_a_formula_check_of_mains_tree_stands_while_main_holds(
    tmp_path, monkeypatch, request, capsys
):
    fx = request.getfixturevalue("fakes")
    _in_a_repo(tmp_path)
    path = _formula_differs(fx, tmp_path)
    _local_main(monkeypatch, TREE)
    _sort(path)
    _verdicts_file(tmp_path).unlink()
    capsys.readouterr()

    assert cli.main(["reapply", str(path)]) == 0

    assert "verdicts left as they are" not in capsys.readouterr().err
    assert _verdicts_file(tmp_path).exists()


def test_a_stopped_compare_names_compare_and_compare_then_sort_clears_it(
    tmp_path, capsys, request
):
    fx = request.getfixturevalue("fakes")
    path = _formula_differs(fx, tmp_path)
    _sort(path)
    assert len(_check_filed(tmp_path)) == 2
    # As a compare stopped after keeping a new result, before composing:
    # the new result has no formula check, and run.json still files cells.
    held = latest.folder(tmp_path / "cache" / "v", "kipptaf_marts.fct_f")
    (file,) = held.glob("*.json")
    kept = json.loads(file.read_text())
    kept["entry"] = "a newer entry"
    kept["data"].pop("formula_check")
    file.write_text(json.dumps(kept))
    _verdicts_file(tmp_path).unlink()
    capsys.readouterr()

    assert cli.main(["reapply", str(path)]) == 0
    err = capsys.readouterr().err
    assert "compare again to finish the run, then sort" in err
    assert not _verdicts_file(tmp_path).exists()

    # The command it names, then a sort, clears it.
    assert cli.main(["compare", str(path)]) == 0
    _sort(path)
    assert "verdicts left as they are" not in capsys.readouterr().err
    assert _verdicts_file(tmp_path).exists()


def test_a_formula_check_that_records_no_cube_writes_no_verdict(
    tmp_path, capsys, request
):
    fx = request.getfixturevalue("fakes")
    path = _formula_differs(fx, tmp_path)
    _sort(path)
    assert len(_check_filed(tmp_path)) == 2
    # As a check kept before checks recorded their Cube, its cells filed.
    held = latest.folder(tmp_path / "cache" / "v", "kipptaf_marts.fct_f")
    legacy = {k: v for k, v in _kept_check(tmp_path).items() if k != "computed_on"}
    latest.add_formula_check(held, "ada-region", legacy)
    _verdicts_file(tmp_path).unlink()
    capsys.readouterr()

    assert cli.main(["reapply", str(path)]) == 0

    err = capsys.readouterr().err
    assert "the formula check of ada-region records no Cube it ran on" in err


def test_cells_filed_with_no_kept_check_write_no_verdict(tmp_path, capsys, request):
    fx = request.getfixturevalue("fakes")
    path = _formula_differs(fx, tmp_path)
    _sort(path)
    assert len(_check_filed(tmp_path)) == 2
    # The check is gone, or kept for an older result, yet the cells stay filed.
    held = latest.folder(tmp_path / "cache" / "v", "kipptaf_marts.fct_f")
    latest.add_formula_check(
        held, "ada-region", {**_kept_check(tmp_path), "fingerprint": "older"}
    )
    _verdicts_file(tmp_path).unlink()
    capsys.readouterr()

    assert cli.main(["reapply", str(path)]) == 0

    err = capsys.readouterr().err
    assert "no formula check of ada-region's latest result is kept" in err
    assert not _verdicts_file(tmp_path).exists()
    assert not _verdicts_file(tmp_path).exists()


def test_a_production_facts_run_against_a_hand_started_cube_keeps_nothing(
    tmp_path, monkeypatch, request
):
    fx = request.getfixturevalue("fakes")
    monkeypatch.setenv("CUBE_REST_URL", HAND_STARTED_URL)
    path = _formula_differs(fx, tmp_path)
    run_json = _latest_run(tmp_path)
    before = run_json.read_bytes()
    since = len(fx.bq.log)

    _sort(path)

    assert len(_formula_runs(fx.bq, since)) == 4
    assert run_json.read_bytes() == before
    assert _kept_check(tmp_path) == {}


def test_a_check_kept_on_another_cube_is_checked_again(tmp_path, monkeypatch, request):
    fx = request.getfixturevalue("fakes")
    _in_a_repo(tmp_path)
    # The sides agree on matched rows: coverage decides, so the cells keep
    # their row groups and stay checkable.
    path = _miami_differs(fx, tmp_path)
    real = cli._cube_session
    _local_main(monkeypatch, TREE)
    _sort(path)
    assert _kept_check(tmp_path)["computed_on"] == {
        "cube_host": "localhost:4123",
        "tree": TREE,
    }
    since = len(fx.bq.log)
    _sort(path)
    # The same tree of main's Cube source: reused.
    assert _formula_runs(fx.bq, since) == []

    monkeypatch.setattr(cli, "_cube_session", real)
    monkeypatch.setenv("CUBE_REST_URL", PRODUCTION_URL)
    since = len(fx.bq.log)
    _sort(path)

    assert len(_formula_runs(fx.bq, since)) == 4
    assert _kept_check(tmp_path)["computed_on"] == {
        "cube_host": "cube.test",
        "tree": None,
    }


@pytest.mark.parametrize(
    ("run", "sorted_on", "keeps"),
    [
        ({}, {"cube_host": "cube.test", "tree": None}, True),
        ({}, {"cube_host": "localhost:4123", "tree": TREE}, True),
        ({}, {"cube_host": "localhost:4000", "tree": None}, False),
        ({}, None, False),
        ({"cube_source": LOCAL_SOURCE}, {"cube_host": "l:1", "tree": TREE}, True),
        ({"cube_source": LOCAL_SOURCE}, {"cube_host": "l:1", "tree": "u" * 40}, False),
        (
            {"cube_source": LOCAL_SOURCE},
            {"cube_host": "cube.test", "tree": None},
            False,
        ),
        # A dev build's run: no verdict is written from it.
        ({"fact": f"{DEV}.fct_f"}, {"cube_host": "localhost:4000", "tree": None}, True),
        # Production facts share their latest results whatever Cube the run
        # was compared on, so only a Cube that may vouch keeps anything.
        (
            {"cube_host": "localhost:4000"},
            {"cube_host": "localhost:4000", "tree": None},
            False,
        ),
        (
            {"cube_host": "localhost:4000"},
            {"cube_host": "cube.test", "tree": None},
            True,
        ),
        # An unrecorded Cube may vouch for nothing, a dev build's run included.
        ({"fact": f"{DEV}.fct_f"}, None, False),
    ],
)
def test_sort_may_keep_only_what_may_vouch_for_the_run(run, sorted_on, keeps):
    run = _run(**{"cube_host": "cube.test", **run})
    assert verdicts.sort_may_keep(run, sorted_on) is keeps


@pytest.mark.usefixtures("fakes")
@pytest.mark.parametrize(
    ("tree", "why"),
    [
        (TREE, ""),
        ("u" * 40, "a local Cube of a src/cube main no longer has"),
    ],
)
def test_a_production_run_sorted_with_local_main_writes_while_main_holds(
    tmp_path, capsys, monkeypatch, tree, why
):
    _in_a_repo(tmp_path)
    path = _file(tmp_path)
    assert cli.main(["compare", str(path)]) == 0
    _local_main(monkeypatch, tree)
    capsys.readouterr()

    _sort(path)

    assert json.loads(_sort_json(tmp_path).read_text())["sorted_on"] == {
        "cube_host": "localhost:4123",
        "tree": TREE,
    }
    err = capsys.readouterr().err
    if why:
        assert why in err and "localhost:4123" in err
        assert not _verdicts_file(tmp_path).exists()
    else:
        assert "verdicts left as they are" not in err
        assert _verdicts_file(tmp_path).is_file()


def test_a_production_compare_after_a_run_on_another_host_recomposes(
    tmp_path, capsys, monkeypatch, request
):
    request.getfixturevalue("fakes")
    path = _file(tmp_path)
    assert cli.main(["compare", str(path)]) == 0
    _sort(path)
    monkeypatch.setenv("CUBE_REST_URL", HAND_STARTED_URL)
    assert cli.main(["compare", str(path), "--all"]) == 0
    assert json.loads(_latest_run(tmp_path).read_text())["cube_host"] == (
        "localhost:4000"
    )
    assert json.loads(_verdicts_file(tmp_path).read_text())["stale"] is False
    monkeypatch.setenv("CUBE_REST_URL", PRODUCTION_URL)
    capsys.readouterr()

    # Nothing to compare, but the run must record production as its Cube.
    assert cli.main(["compare", str(path)]) == 0

    captured = capsys.readouterr()
    assert (
        "Composing run.json again to record the Cube it was checked against"
        in captured.out
    )
    assert json.loads(_latest_run(tmp_path).read_text())["cube_host"] == "cube.test"
    assert json.loads(_verdicts_file(tmp_path).read_text())["stale"] is True
    assert "until `sort`" in captured.err


def _local_main(monkeypatch, tree):
    """Commands from here on query a local server of main's Cube source: each
    Cube session serves `LOCAL_SOURCE`, which compare records, and main's
    `src/cube` tree is `tree` (raised when an exception). Returns the
    repositories main's tree is read from."""
    real = cli._cube_session

    @contextlib.contextmanager
    def serving(args, known=None, check=None):
        if check is not None:
            check(LOCAL_SOURCE["tree"])
        with real(args, known) as (cube, host, _):
            yield cube, host, LOCAL_SOURCE

    monkeypatch.setattr(cli, "_cube_session", serving)
    monkeypatch.setenv("CUBE_REST_URL", "http://localhost:4123/cubejs-api/v1")
    repos = []

    def main_tree(repo):
        repos.append(Path(repo).resolve())
        if isinstance(tree, Exception):
            raise tree
        return tree

    monkeypatch.setattr(local_main, "main_tree", main_tree)
    return repos


def _in_a_repo(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)


@pytest.mark.usefixtures("fakes")
def test_a_local_run_of_mains_cube_source_writes_the_verdicts(tmp_path, monkeypatch):
    _in_a_repo(tmp_path)
    path = _file(tmp_path)
    assert cli.main(["compare", str(path)]) == 0
    _sort(path)
    before = json.loads(_verdicts_file(tmp_path).read_text())
    repos = _local_main(monkeypatch, TREE)

    assert cli.main(["compare", str(path), "--all"]) == 0
    assert json.loads(_verdicts_file(tmp_path).read_text())["stale"] is True

    _sort(path)

    after = json.loads(_verdicts_file(tmp_path).read_text())
    assert after["stale"] is False
    assert after["moment"] == _latest_run(tmp_path).parent.name
    assert after["members"] == before["members"]
    # Main's tree is read from the repository holding the validation file.
    assert repos and set(repos) == {tmp_path.resolve()}


@pytest.mark.usefixtures("fakes")
@pytest.mark.parametrize(
    ("tree", "why"),
    [
        ("u" * 40, "main's src/cube changed since this run"),
        (
            pipeline.Refusal("git fetch origin main failed: offline"),
            "git fetch origin main failed: offline",
        ),
    ],
)
def test_a_local_run_main_no_longer_matches_leaves_the_verdicts_untouched(
    tmp_path, capsys, monkeypatch, tree, why
):
    _in_a_repo(tmp_path)
    path = _file(tmp_path)
    assert cli.main(["compare", str(path)]) == 0
    _sort(path)
    before = _verdicts_file(tmp_path).read_text()
    _local_main(monkeypatch, tree)
    capsys.readouterr()

    assert cli.main(["compare", str(path), "--all"]) == 0
    assert _verdicts_file(tmp_path).read_text() == before
    assert why in capsys.readouterr().err

    _sort(path)
    assert _verdicts_file(tmp_path).read_text() == before
    assert why in capsys.readouterr().err


@pytest.mark.usefixtures("fakes")
@pytest.mark.parametrize("also_facts", [None, ["kipptaf_marts.fct_other"]])
def test_a_run_not_recording_the_files_also_facts_writes_no_verdicts(
    tmp_path, capsys, also_facts
):
    # None: a run saved before runs recorded their also_facts.
    path = _file(tmp_path)
    assert cli.main(["compare", str(path)]) == 0
    _sort(path)
    run_json = _latest_run(tmp_path)
    data = json.loads(run_json.read_text())
    if also_facts is None:
        data.pop("also_facts", None)
    else:
        data["also_facts"] = also_facts
    run_json.write_text(json.dumps(data))
    _verdicts_file(tmp_path).unlink()
    capsys.readouterr()

    assert cli.main(["reapply", str(path)]) == 0

    assert not _verdicts_file(tmp_path).exists()
    assert "only from production runs" in capsys.readouterr().err


@pytest.mark.usefixtures("fakes")
def test_a_dev_config_with_no_saved_run_leaves_the_production_verdicts(
    tmp_path, capsys
):
    path = _file(tmp_path)
    assert cli.main(["compare", str(path)]) == 0
    _sort(path)
    before = _verdicts_file(tmp_path).read_text()
    own = load_view_config(path)
    capsys.readouterr()

    # The dev build has no saved run: its refusal must not mark production's
    # verdicts stale.
    written = verdicts.write(
        with_fact_dataset(own, DEV), tmp_path / "cache", tmp_path, own
    )

    assert written is None
    assert _verdicts_file(tmp_path).read_text() == before
    assert "only from production runs" in capsys.readouterr().err


@pytest.mark.usefixtures("fakes")
def test_a_sort_naming_the_production_dataset_writes_the_verdicts(tmp_path):
    path = _file(tmp_path)
    assert cli.main(["compare", str(path)]) == 0

    argv = ["sort", str(path), "--no-trace", "--no-explanations"]
    assert cli.main([*argv, "--fact-dataset", "kipptaf_marts"]) == 0

    assert json.loads(_verdicts_file(tmp_path).read_text())["members"] == MIAMI_OPEN


@pytest.mark.usefixtures("fakes")
def test_a_stale_or_missing_sort_writes_no_verdicts_and_marks_old_ones_stale(
    tmp_path, capsys
):
    path = _file(tmp_path)
    assert cli.main(["compare", str(path)]) == 0
    assert cli.main(["reapply", str(path)]) == 0
    err = capsys.readouterr().err
    assert "verdicts not written" in err
    assert "Asana sync" in err and "until `sort` runs" in err
    assert not _verdicts_file(tmp_path).exists()

    _sort(path)
    before = json.loads(_verdicts_file(tmp_path).read_text())
    sorted_ = _latest_run(tmp_path).parent / "sort.json"
    loaded = json.loads(sorted_.read_text())
    loaded["moment"]["end"] = "2026-01-01T00:00:00+00:00"
    sorted_.write_text(json.dumps(loaded))

    assert cli.main(["reapply", str(path)]) == 0

    err = capsys.readouterr().err
    assert "verdicts not written" in err and "until `sort` runs" in err
    # The old verdicts may not hold now: the sync counts them as failing.
    assert json.loads(_verdicts_file(tmp_path).read_text()) == {
        **before,
        "stale": True,
    }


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


def test_build_carries_sheets():
    cfg = _cfg(_comparison("a", measure="m"))
    run = _run(Applied(open=[]))
    sheets = {"checked": "2026-12-11T00:00:00Z", "not_covered": ["S2"]}

    got = verdicts.build(cfg, run, {"items": []}, sheets=sheets)

    assert list(got)[-2:] == ["members", "sheets"]
    assert got["sheets"] == sheets
    assert verdicts.build(cfg, run, {"items": []})["sheets"] is None


@pytest.mark.usefixtures("fakes")
def test_write_carries_the_saved_sheet_check(tmp_path):
    path = _file(tmp_path, YML + f"asana_dashboard: '{GID}'\n")
    assert cli.main(["compare", str(path)]) == 0
    sheet_coverage.save(
        tmp_path / "cache", "v", sheet_coverage.Coverage(NOW, {"wb": ["Only"]})
    )

    _sort(path)

    written = json.loads(_verdicts_file(tmp_path).read_text())
    assert written["sheets"] == {"checked": NOW, "not_covered": ["Only"]}


@pytest.mark.usefixtures("fakes")
def test_write_says_when_there_is_no_saved_sheet_check(tmp_path, capsys):
    path = _file(tmp_path, YML + f"asana_dashboard: '{GID}'\n")
    assert cli.main(["compare", str(path)]) == 0
    capsys.readouterr()

    _sort(path)

    err = capsys.readouterr().err
    assert "v: sheets not checked: no saved check; run validate" in err


def test_the_asana_sync_reads_what_build_writes():
    cfg = dataclasses.replace(
        _cfg(
            _comparison("a", measure="m", dims=("d",)),
            _comparison("b", measure="n", dims=("d",)),
        ),
        asana_dashboard=GID,
    )
    run = _run(Applied(open=[_group("b")]))
    written = verdicts.build(cfg, run, {"items": [_item(_group("b"))]})
    name = f"src/cube/validation/verdicts/{written['key']}.json"
    sync = _asana_sync()

    by_dash, unlinked, malformed, stale, named, uncovered = sync.read_verdicts(
        [(name, verdicts.dumps(written))]
    )

    assert (unlinked, malformed, stale, named) == ([], [], [], [("v", GID)])
    # `d` passes through `a`; `b`'s failure lands on its measure only.
    assert sync.want_validated({"v.m", "d"}, [GID], by_dash) == (True, [])
    assert sync.want_validated({"v.n"}, [GID], by_dash) == (False, [(GID, ["v.n"])])

    # Compared since the sort: every member fails.
    by_dash, _, _, stale, _, _ = sync.read_verdicts(
        [(name, verdicts.dumps({**written, "stale": True}))]
    )
    assert stale == ["v"]
    assert sync.want_validated({"v.m"}, [GID], by_dash) == (False, [(GID, ["v.m"])])
