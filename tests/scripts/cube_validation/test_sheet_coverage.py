import contextlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
import tableauserverclient as TSC

# trunk-ignore(pyright/reportAttributeAccessIssue): conftest.py registers cube_validation
from cube_validation import pipeline, sheet_coverage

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
    <worksheet name="Shown A"><table><rows>[ds].[sum:n:qk]</rows></table></worksheet>
    <worksheet name="Shown B"><table><rows>[ds].[sum:n:qk]</rows></table></worksheet>
    <worksheet name="Hidden"><table><rows>[ds].[sum:n:qk]</rows></table></worksheet>
    <worksheet name="Title"/>
  </worksheets>
  <dashboards>
    <dashboard name="Public">
      <zones>
        <zone name="Shown A"/><zone name="Shown B"/><zone name="Title"/>
      </zones>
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


def test_published_worksheets_leave_out_sheets_that_show_no_number():
    assert "Title" not in sheet_coverage.published_worksheets(TWB, ["Public"])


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
    assert "bad2.yml: skipped for sheet coverage:" in err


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


class FakeTableau:
    """Two published sheets (`Shown A`, `Shown B`) behind the view `Public`."""

    def __init__(self, error: Exception | None = None):
        self.error = error
        self.asked: list[str] = []

    def view_names(self, luid):
        self.asked.append(luid)
        if self.error:
            raise self.error
        return {"Public"}

    def download_twb(self, luid):
        return TWB


def _session(tbl):
    @contextlib.contextmanager
    def session():
        yield tbl

    return session


def _step(path, cfg, tbl, cache_root, session=None):
    return sheet_coverage.coverage_step(
        path,
        cfg,
        session=session or _session(tbl),
        cache_root=cache_root,
        now=lambda: datetime(2026, 12, 11, tzinfo=timezone.utc),
    )


def test_coverage_step_saves_and_prints_the_gaps(tmp_path, capsys):
    path = _file(tmp_path, "a.yml", None, "Shown A")
    cfg = load_view_config(path)
    tbl = FakeTableau()

    got = _step(path, cfg, tbl, tmp_path / "cache")

    assert got == sheet_coverage.Coverage(NOW, {"wb1": ["Shown A", "Shown B"]})
    assert sheet_coverage.load(tmp_path / "cache", "a") == got
    assert tbl.asked == ["wb1"]
    assert capsys.readouterr().out.splitlines() == [
        "Sheets not covered: 1",
        "  Shown B",
    ]


def test_coverage_step_keeps_checked_when_the_worksheets_did_not_change(tmp_path):
    path = _file(tmp_path, "a.yml", None, "Shown A")
    cfg = load_view_config(path)
    cache = tmp_path / "cache"
    saved = sheet_coverage.Coverage("old", {"wb1": ["Shown A", "Shown B"]})
    sheet_coverage.save(cache, "a", saved)

    got = _step(path, cfg, FakeTableau(), cache)

    assert got == saved
    assert sheet_coverage.load(cache, "a") == saved


def test_coverage_step_gives_a_new_checked_when_the_worksheets_changed(tmp_path):
    path = _file(tmp_path, "a.yml", None, "Shown A")
    cfg = load_view_config(path)
    cache = tmp_path / "cache"
    sheet_coverage.save(
        cache, "a", sheet_coverage.Coverage("old", {"wb1": ["Shown A"]})
    )

    got = _step(path, cfg, FakeTableau(), cache)

    assert got == sheet_coverage.Coverage(NOW, {"wb1": ["Shown A", "Shown B"]})
    assert sheet_coverage.load(cache, "a") == got


def test_coverage_step_saves_nothing_when_one_workbook_errs(tmp_path, capsys):
    path = _file(tmp_path, "a.yml", None, "Shown A")
    cfg = load_view_config(path)
    old = sheet_coverage.Coverage("old", {"wb1": ["Shown A"]})
    sheet_coverage.save(tmp_path / "cache", "a", old)
    before = (tmp_path / "cache" / "a" / "coverage.json").read_text()
    tbl = FakeTableau(TSC.ServerResponseError("404", "Resource Not Found", "gone"))

    assert _step(path, cfg, tbl, tmp_path / "cache") is None

    assert (tmp_path / "cache" / "a" / "coverage.json").read_text() == before
    out = capsys.readouterr().out
    assert out.startswith("Sheets not checked: workbook wb1: 404 ")


def test_coverage_step_says_why_with_no_workbook(tmp_path, capsys):
    path = tmp_path / "a.yml"
    cfg = _cfg(workbook="")
    opened = []

    @contextlib.contextmanager
    def session():
        opened.append(1)
        yield FakeTableau()

    assert _step(path, cfg, None, tmp_path / "cache", session) is None

    assert capsys.readouterr().out == (
        "Sheets not checked: no comparison names a workbook.\n"
    )
    assert not (tmp_path / "cache").exists()


def test_coverage_step_prints_a_refusal_as_its_text(tmp_path, capsys):
    path = _file(tmp_path, "a.yml", None, "Shown A")

    @contextlib.contextmanager
    def session():
        raise pipeline.Refusal("set TABLEAU_X to sign in to Tableau")
        yield

    assert _step(path, load_view_config(path), None, tmp_path, session) is None

    assert capsys.readouterr().out == (
        "Sheets not checked: set TABLEAU_X to sign in to Tableau\n"
    )


def test_coverage_step_names_the_type_of_any_other_error(tmp_path, capsys):
    path = _file(tmp_path, "a.yml", None, "Shown A")
    tbl = FakeTableau(ValueError("boom"))

    assert _step(path, load_view_config(path), tbl, tmp_path) is None

    assert capsys.readouterr().out == "Sheets not checked: ValueError: boom\n"


def test_coverage_lines_say_when_every_sheet_is_covered():
    cov = sheet_coverage.Coverage(NOW, {"wb1": ["A"]})

    assert sheet_coverage.coverage_lines(cov, [_cfg("A")]) == [
        "Every published sheet is covered."
    ]


def test_coverage_lines_list_stale_not_compared_entries():
    cov = sheet_coverage.Coverage(NOW, {"wb1": ["A", "B"]})
    cfg = _cfg("A", not_compared=["Gone"])

    assert sheet_coverage.coverage_lines(cov, [cfg]) == [
        "Sheets not covered: 1",
        "  B",
        "Stale not_compared entries: 1",
        "  Gone",
    ]


def test_sheets_verdict_is_none_without_a_saved_check(tmp_path):
    own = _file(tmp_path, "a.yml", None, "S1")

    got = sheet_coverage.sheets_verdict(
        load_view_config(own), tmp_path / "cache", tmp_path
    )

    assert got is None


def test_sheets_verdict_says_when_there_is_no_saved_check(tmp_path, capsys):
    own = _file(tmp_path, "a.yml", None, "S1")

    sheet_coverage.sheets_verdict(load_view_config(own), tmp_path / "cache", tmp_path)

    assert capsys.readouterr().err == (
        "a: sheets not checked: no saved check; run validate\n"
    )


def test_sheets_verdict_is_none_for_a_workbook_the_save_never_read(tmp_path, capsys):
    own = _file(tmp_path, "a.yml", None, "S1")
    sheet_coverage.save(
        tmp_path / "cache", "a", sheet_coverage.Coverage(NOW, {"wb0": ["S1"]})
    )

    got = sheet_coverage.sheets_verdict(
        load_view_config(own), tmp_path / "cache", tmp_path
    )

    assert got is None
    assert "workbook wb1 is named since the last check" in capsys.readouterr().err


def test_sheets_verdict_lists_todays_gaps(tmp_path):
    own = _file(tmp_path, "a.yml", None, "S1")
    cov = sheet_coverage.Coverage(NOW, {"wb1": ["S1", "S2"]})
    sheet_coverage.save(tmp_path / "cache", "a", cov)

    got = sheet_coverage.sheets_verdict(
        load_view_config(own), tmp_path / "cache", tmp_path
    )

    assert got == {"checked": NOW, "not_covered": ["S2"]}


def test_sheets_verdict_is_none_and_says_why_when_reading_the_files_fails(
    tmp_path, capsys, monkeypatch
):
    own = _file(tmp_path, "a.yml", "1", "S1")
    sheet_coverage.save(
        tmp_path / "cache", "a", sheet_coverage.Coverage(NOW, {"wb1": ["S1"]})
    )

    def boom(path, cfg):
        raise PermissionError("denied")

    monkeypatch.setattr(sheet_coverage, "dashboard_files", boom)

    got = sheet_coverage.sheets_verdict(
        load_view_config(own), tmp_path / "cache", tmp_path
    )

    assert got is None
    assert (
        capsys.readouterr().err
        == "a: sheet coverage not read: PermissionError: denied\n"
    )
