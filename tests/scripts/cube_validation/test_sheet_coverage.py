import json
from pathlib import Path

import pytest

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation import sheet_coverage

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation.config import (
    Comparison,
    NotCompared,
    ViewConfig,
    load_view_config,
)

TWB = """\
<workbook>
  <worksheets>
    <worksheet name="Shown A"/>
    <worksheet name="Shown B"/>
    <worksheet name="Hidden"/>
  </worksheets>
  <dashboards>
    <dashboard name="Public">
      <zones><zone name="Shown A"/><zone name="Shown B"/></zones>
    </dashboard>
    <dashboard name="Draft">
      <zones><zone name="Hidden"/></zones>
    </dashboard>
  </dashboards>
</workbook>
"""

GID_LINE = 'asana_dashboard: "{gid}"\n'
FILE = """\
view: v
fact: ds.fct
{gid_line}comparisons:
  - id: c1
    measure: m
    workbook: wb1
    sheet: {sheet}
"""

NOW = "2026-12-11T00:00:00Z"


def _cfg(*sheets, not_compared=(), workbook="wb1", gid=None) -> ViewConfig:
    return ViewConfig(
        view="v",
        fact="ds.fct",
        comparisons=[
            Comparison(id=f"c{i}", measure="m", workbook=workbook, sheet=s)
            for i, s in enumerate(sheets)
        ],
        not_compared=[NotCompared(sheet=s, why="w") for s in not_compared],
        asana_dashboard=gid,
    )


def _file(tmp_path: Path, name: str, gid: str | None, sheet: str) -> Path:
    path = tmp_path / name
    path.write_text(
        FILE.format(gid_line=GID_LINE.format(gid=gid) if gid else "", sheet=sheet)
    )
    return path


def test_published_worksheets_leaves_out_dashboards_and_unpublished_sheets():
    assert sheet_coverage.published_worksheets(TWB, ["Public"]) == {
        "Shown A",
        "Shown B",
    }


def test_dashboard_files_reads_siblings_sharing_the_asana_dashboard(tmp_path):
    _file(tmp_path, "a.yml", "1", "S1")
    own = _file(tmp_path, "b.yml", "1", "S2")
    _file(tmp_path, "c.yml", "2", "S3")
    _file(tmp_path, "d.yml", None, "S4")

    got = sheet_coverage.dashboard_files(own, load_view_config(own))

    assert [c.key for c in got] == ["b", "a"]


def test_dashboard_files_is_the_file_alone_without_an_asana_dashboard(tmp_path):
    own = _file(tmp_path, "a.yml", None, "S1")
    _file(tmp_path, "b.yml", None, "S2")
    cfg = load_view_config(own)

    assert sheet_coverage.dashboard_files(own, cfg) == [cfg]


def test_dashboard_files_skips_a_sibling_that_fails_to_load(tmp_path, capsys):
    own = _file(tmp_path, "a.yml", "1", "S1")
    _file(tmp_path, "b.yml", "1", "S2")
    (tmp_path / "bad.yml").write_text("view: [")
    (tmp_path / "bad2.yml").write_text("view: v\n")

    got = sheet_coverage.dashboard_files(own, load_view_config(own))

    err = capsys.readouterr().err
    assert [c.key for c in got] == ["a", "b"]
    assert "bad.yml: skipped for sheet coverage:" in err


def test_workbooks_ignores_comparisons_without_workbook_or_sheet():
    a = _cfg("S1", workbook="wb2")
    b = ViewConfig(
        view="v",
        fact="ds.fct",
        comparisons=[
            Comparison(id="x", measure="m", workbook="wb9"),
            Comparison(id="y", measure="m", sheet="S"),
            Comparison(id="z", measure="m", workbook="wb1", sheet="S"),
        ],
    )

    assert sheet_coverage.workbooks([a, b]) == ["wb1", "wb2"]


def test_gaps_count_an_off_comparison_and_a_not_compared_sheet_as_covered():
    cov = sheet_coverage.Coverage(NOW, {"wb1": ["A", "B", "C", "D"]})
    off = Comparison(id="o", measure="m", workbook="wb1", sheet="A", confirmed=False)
    cfg = ViewConfig(
        view="v", fact="ds.fct", comparisons=[off], not_compared=[NotCompared("B", "w")]
    )

    assert sheet_coverage.gaps(cov, [cfg]) == ["C", "D"]


def test_gaps_follow_todays_comparisons_not_the_saved_check(tmp_path):
    cov = sheet_coverage.Coverage(NOW, {"wb1": ["A", "B"]})
    sheet_coverage.save(tmp_path, "k", cov)

    assert sheet_coverage.gaps(cov, [_cfg("A")]) == ["B"]
    assert sheet_coverage.gaps(cov, [_cfg("A", "B")]) == []


def test_stale_entries_name_unpublished_and_compared_sheets():
    cov = sheet_coverage.Coverage(NOW, {"wb1": ["A", "B"]})
    cfg = _cfg("A", not_compared=["A", "Gone", "B"])

    assert sheet_coverage.stale_entries(cov, [cfg]) == ["A", "Gone"]


def test_save_then_load_round_trips(tmp_path):
    cov = sheet_coverage.Coverage(NOW, {"wb1": ["A", "B"]})

    path = sheet_coverage.save(tmp_path, "k", cov)

    assert path == tmp_path / "k" / "coverage.json"
    assert json.loads(path.read_text()) == {
        "checked": cov.checked,
        "workbooks": cov.workbooks,
    }
    assert sheet_coverage.load(tmp_path, "k") == cov


def test_load_is_none_without_a_file(tmp_path):
    assert sheet_coverage.load(tmp_path, "k") is None


@pytest.mark.parametrize("payload", ["{", "[]", '{"checked": 1}'])
def test_load_is_none_for_an_unreadable_or_misshapen_file(tmp_path, payload):
    (tmp_path / "k").mkdir()
    (tmp_path / "k" / "coverage.json").write_text(payload)

    assert sheet_coverage.load(tmp_path, "k") is None
