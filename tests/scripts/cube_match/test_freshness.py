from datetime import UTC, datetime

# trunk-ignore(pyright/reportMissingImports): registered by conftest.py
from cube_match import dashfile, freshness
from cube_match.compare import Cell

PUBLISHED = "2026-12-16T10:10:29+00:00"


def _dashboard():
    formula = dashfile.Formula(
        number="BAN 1 - Rate",
        dashboard="meeting over expected",
        cube="pct_aimline_meeting",
        confirmed_on="2026-12-17",
        workbook_published=PUBLISHED,
        member_text={"v.pct_aimline_meeting": "COUNT(meeting)"},
    )
    sheet = dashfile.Sheet(
        name="BAN 1",
        cube_query={
            "measures": ["v.pct_aimline_meeting"],
            "dimensions": ["v.region_name"],
        },
        keys=["region"],
        decimals=1,
        percent=True,
        formulas=[formula],
    )
    return dashfile.Dashboard(
        key="lit",
        workbook="wb",
        views=["v"],
        owner_role="Teaching & Learning",
        asana_task="1",
        sheets=[sheet],
    )


def _members(text="COUNT(meeting)"):
    return {
        "v.pct_aimline_meeting": {
            "kind": "measure",
            "type": "number",
            "sql_text": text,
        },
        "v.unrelated": {
            "kind": "measure",
            "type": "number",
            "sql_text": "SUM(changed)",
        },
    }


def test_unrelated_member_change_reconfirms_nothing():
    published = datetime.fromisoformat(PUBLISHED)
    assert freshness.to_reconfirm(_dashboard(), published, _members()) == []


def test_changed_member_text_reconfirms_its_formula():
    published = datetime.fromisoformat(PUBLISHED)
    stale = freshness.to_reconfirm(_dashboard(), published, _members("COUNT(other)"))
    assert [f.number for f in stale] == ["BAN 1 - Rate"]


def test_newer_workbook_reconfirms_its_formulas():
    newer = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)
    stale = freshness.to_reconfirm(_dashboard(), newer, _members())
    assert [f.number for f in stale] == ["BAN 1 - Rate"]


def test_missing_member_reconfirms_its_formula():
    published = datetime.fromisoformat(PUBLISHED)
    stale = freshness.to_reconfirm(_dashboard(), published, {})
    assert len(stale) == 1


def _served(refreshed, fact_modified, served_value):
    sheet = _dashboard().sheets[0]
    logic = [Cell(("Camden",), 22.5, 22.5, "match")]
    rows = [{"v.region_name": "Camden", "v.pct_aimline_meeting": served_value}]
    return freshness.served(sheet, logic, rows, refreshed, fact_modified)


def test_rollup_lag_is_noted_not_counted():
    out = _served(
        refreshed=datetime(2026, 12, 17, 8, 0, tzinfo=UTC),
        fact_modified=datetime(2026, 12, 17, 9, 0, tzinfo=UTC),
        served_value=0.2,
    )
    assert out.differing == 1
    assert out.lag_explains is True


def test_fresh_rollup_gap_counts():
    out = _served(
        refreshed=datetime(2026, 12, 17, 10, 0, tzinfo=UTC),
        fact_modified=datetime(2026, 12, 17, 9, 0, tzinfo=UTC),
        served_value=0.2,
    )
    assert out.differing == 1
    assert out.lag_explains is False


def test_served_matches_on_display_scale():
    out = _served(None, datetime(2026, 12, 17, 9, 0, tzinfo=UTC), 0.22499999)
    assert out.differing == 0
