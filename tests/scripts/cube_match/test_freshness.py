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
        member_fingerprints={"v.pct_aimline_meeting": "aaa"},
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


def _members(fp="aaa"):
    return {"v.pct_aimline_meeting": fp, "v.unrelated": "changed"}


def test_unrelated_member_change_reconfirms_nothing():
    published = datetime.fromisoformat(PUBLISHED)
    assert freshness.to_reconfirm(_dashboard(), published, _members()) == []


def test_changed_member_text_reconfirms_its_formula():
    published = datetime.fromisoformat(PUBLISHED)
    stale = freshness.to_reconfirm(_dashboard(), published, _members("bbb"))
    assert [f.number for f in stale] == ["BAN 1 - Rate"]


def test_newer_workbook_reconfirms_its_formulas():
    newer = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)
    stale = freshness.to_reconfirm(_dashboard(), newer, _members())
    assert [f.number for f in stale] == ["BAN 1 - Rate"]


def test_empty_fingerprint_reconfirms_its_formula():
    published = datetime.fromisoformat(PUBLISHED)
    assert len(freshness.to_reconfirm(_dashboard(), published, _members(""))) == 1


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


def test_boolean_and_date_keys_match_bigquery_text():
    assert freshness.norm_key(True) == "true"
    assert freshness.norm_key("False") == "false"
    assert freshness.norm_key("2026-08-24T00:00:00.000") == "2026-08-24"
    assert freshness.norm_key(3) == "3"


def test_unknown_fact_time_never_explains():
    out = _served(datetime(2026, 12, 17, 8, 0, tzinfo=UTC), None, 0.2)
    assert out.differing == 1
    assert out.lag_explains is False


def _formula_sheet(workbook_fingerprint):
    f = dashfile.Formula(
        "Rate",
        "d",
        "c",
        "2026-12-17",
        "2026-12-17T10:00:00+00:00",
        {"v.pct": "fp1"},
        workbook_fingerprint=workbook_fingerprint,
    )
    return dashfile.Dashboard(
        key="lit",
        workbook="wb",
        views=["v"],
        owner_role="Teaching & Learning",
        asana_task="1",
        sheets=[dashfile.Sheet(name="BAN 1", formulas=[f])],
    )


LATER = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)


def test_republished_with_the_sheets_calculations_unchanged_needs_no_reconfirm():
    d = _formula_sheet("wbfp")
    assert freshness.to_reconfirm(d, LATER, {"v.pct": "fp1"}, {"BAN 1": "wbfp"}) == []


def test_republished_with_a_changed_calculation_needs_reconfirm():
    d = _formula_sheet("wbfp")
    stale = freshness.to_reconfirm(d, LATER, {"v.pct": "fp1"}, {"BAN 1": "other"})
    assert [f.number for f in stale] == ["Rate"]


def test_no_recorded_workbook_fingerprint_falls_back_to_the_publish_date():
    d = _formula_sheet("")
    stale = freshness.to_reconfirm(d, LATER, {"v.pct": "fp1"}, {"BAN 1": "wbfp"})
    assert [f.number for f in stale] == ["Rate"]


def test_a_naive_recorded_publish_time_reads_as_utc():
    d = _dashboard()
    d.sheets[0].formulas[0].workbook_published = "2026-12-16T10:10:29"
    published = datetime.fromisoformat(PUBLISHED)
    assert freshness.to_reconfirm(d, published, _members()) == []


def test_an_empty_recorded_publish_time_asks_for_reconfirmation():
    d = _dashboard()
    d.sheets[0].formulas[0].workbook_published = ""
    published = datetime.fromisoformat(PUBLISHED)
    assert [f.number for f in freshness.to_reconfirm(d, published, _members())] == [
        "BAN 1 - Rate"
    ]


def test_rollup_lag_is_judged_against_the_fact_tables_only():
    old = datetime(2026, 12, 18, 5, 0, tzinfo=UTC)
    new = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)
    stamps = {
        "kipptaf_marts.fct_assessment_scores_enrollment_scoped": old,
        "kipptaf_marts.dim_students": new,
    }
    assert freshness.fact_modified(stamps) == old
    assert freshness.fact_modified({"kipptaf_marts.dim_students": new}) == new
    assert freshness.fact_modified({}) is None


def _with_filters():
    d = _dashboard()
    d.sheets[0].filters = [
        dashfile.FilterMap(
            "Academic Year", "academic_year", "v.academic_year", ["2025"]
        ),
        dashfile.FilterMap(
            "Grade Level", "grade_level", "v.grade_level", ["K", None], exclude=True
        ),
    ]
    return d


def _published(year="2025", exclude=True, extra=()):
    return {
        "BAN 1": [
            {
                "caption": "Academic Year",
                "kind": "categorical",
                "values": [year],
                "exclude": False,
            },
            {
                "caption": "Grade Level",
                "kind": "categorical",
                "values": ["K", None],
                "exclude": exclude,
            },
            {
                "caption": "Test Date",
                "kind": "range",
                "values": ["2026-01-01", "2026-06-30"],
                "exclude": False,
            },
            *extra,
        ]
    }


def test_matching_published_filters_drift_nothing():
    d = _with_filters()
    d.sheets[0].filters.append(dashfile.FilterMap("Test Date", "test_date", None))
    assert freshness.filter_drift(d, _published()) == []


def test_a_changed_default_or_a_new_filter_is_named():
    d = _with_filters()
    d.sheets[0].filters.append(dashfile.FilterMap("Test Date", "test_date", None))
    new = {"caption": "School", "kind": "categorical", "values": None, "exclude": False}
    drift = freshness.filter_drift(
        d, _published(year="2026", exclude=False, extra=[new])
    )
    assert ("BAN 1", "filter Academic Year: the published default changed") in drift
    assert ("BAN 1", "filter Grade Level: the published default changed") in drift
    assert ("BAN 1", "filter School: published but not in the dashboard file") in drift
