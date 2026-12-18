from pathlib import Path

# trunk-ignore(pyright/reportMissingImports): registered by conftest.py
from cube_match import workbook

TWB = (Path(__file__).parent / "fixtures" / "small.twb").read_text(encoding="utf-8")


def test_reads_sheets_on_published_dashboards():
    sheets = workbook.read(TWB)
    assert [s.name for s in sheets] == ["BAN 1"]
    assert sheets[0].dashboards == ["Region Overview"]


def test_filter_values_and_kind():
    sheet = workbook.read(TWB)[0]
    by_caption = {f["caption"]: f for f in sheet.filters}
    assert by_caption["Region"]["kind"] == "categorical"
    assert by_caption["Region"]["values"] == ["Camden", "Newark"]
    assert by_caption["Region"]["field"] == "region"
    assert by_caption["grade_level"]["kind"] == "range"
    assert by_caption["grade_level"]["values"] == ["3", "8"]


def test_calc_formula_text():
    sheet = workbook.read(TWB)[0]
    assert sheet.calcs["Rate"].startswith("COUNTD(IF [met]")


def test_parameters_are_listed():
    assert workbook.read(TWB)[0].parameters == ["Start Window"]


def test_unhide_touches_only_named_windows():
    out = workbook.unhide(TWB, ["BAN 1"])
    assert "<window class='worksheet' name='BAN 1' />" in out
    assert "<window class='worksheet' hidden='true' name='Unused Sheet' />" in out
    assert "<window class='dashboard' hidden='true' name='Old Dashboard' />" in out


def test_exclusive_filter_is_marked_and_null_read_as_none():
    sheet = workbook.read(TWB)[0]
    f = {x["caption"]: x for x in sheet.filters}["expected_test"]
    assert f["exclude"] is True
    assert f["values"] == ["BOY->MOY", None]
    region = {x["caption"]: x for x in sheet.filters}["Region"]
    assert region["exclude"] is False


def _fingerprint(twb):
    return next(s.fingerprint for s in workbook.read(twb) if s.name == "BAN 1")


def test_sheet_fingerprint_changes_with_a_calculation_the_sheet_uses():
    changed = TWB.replace(
        "<calculation class='tableau' formula='COUNTD(IF [met]",
        "<calculation class='tableau' formula='COUNT(IF [met]",
    )
    assert _fingerprint(TWB) and _fingerprint(changed) != _fingerprint(TWB)


def test_sheet_fingerprint_ignores_a_calculation_the_sheet_does_not_use():
    unrelated = TWB.replace(
        "<column caption='Region' datatype='string'",
        "<column caption='Other' datatype='real' name='[Calculation_9]' role='measure'"
        " type='quantitative'><calculation class='tableau' formula='1' /></column>"
        "<column caption='Region' datatype='string'",
        1,
    )
    assert _fingerprint(unrelated) == _fingerprint(TWB)


def test_unhide_matches_a_name_with_an_escaped_character():
    twb = "<window class='worksheet' hidden='true' name='Growth &amp; Mobility' />"
    assert workbook.unhide(twb, ["Growth & Mobility"]) == (
        "<window class='worksheet' name='Growth &amp; Mobility' />"
    )
