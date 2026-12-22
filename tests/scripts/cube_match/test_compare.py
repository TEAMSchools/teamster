import dataclasses

# trunk-ignore(pyright/reportMissingImports): registered by conftest.py
from cube_match import compare, dashfile
from cube_match.warehouse import QueryResult

V = "student_assessment_expectations_view"


def _sheet(**changes):
    base = dashfile.Sheet(
        name="BAN 1",
        measure="pct_aimline_meeting",
        cube_query={
            "measures": [f"{V}.pct_aimline_meeting"],
            "dimensions": [f"{V}.region_name"],
            "filters": [
                {
                    "member": f"{V}.academic_year",
                    "operator": "equals",
                    "values": ["2026"],
                }
            ],
        },
        sql=(
            "SELECT region{dims}, AVG(x) AS value FROM kipptaf_tableau.t "
            "WHERE academic_year = 2026 AND {where} GROUP BY region{dims}"
        ),
        keys=["region"],
        decimals=1,
        percent=True,
        filters=[
            dashfile.FilterMap("Grade Level", "grade_level", f"{V}.grade_level", None),
            dashfile.FilterMap("Has IEP", "iep_status", None, None),
        ],
    )
    return dataclasses.replace(base, **changes)


def _result(*rows):
    names = ["region", "in_dash", "in_cube", "dash_value", "cube_value"]
    return QueryResult([dict(zip(names, r, strict=True)) for r in rows], 0, 0.0)


def test_percent_sheet_compares_on_display_scale():
    sql = compare.cell_sql(_sheet(), "SELECT 1", compare.cube_columns(_sheet()))
    assert "ROUND(CAST(d.value AS NUMERIC) * 100, 1)" in sql
    assert "ROUND(CAST(c.value AS NUMERIC) * 100, 1)" in sql
    cells = compare.cells(_result(("Camden", True, True, 22.5, 22.5)), ["region"])
    assert cells[0].status == "match"


def test_both_blank_is_a_match():
    cells = compare.cells(_result(("Camden", True, True, None, None)), ["region"])
    assert cells[0].status == "match"


def test_blank_dashboard_row_missing_from_cube_is_a_match():
    cells = compare.cells(_result(("Camden", True, False, None, None)), ["region"])
    assert cells[0].status == "match"


def test_zero_vs_blank_has_its_own_status():
    cells = compare.cells(
        _result(("Camden", True, True, None, 0.0), ("Miami", False, True, None, 0.0)),
        ["region"],
    )
    assert [c.status for c in cells] == ["zero_vs_blank", "zero_vs_blank"]


def test_differ_and_one_sided_statuses():
    cells = compare.cells(
        _result(
            ("Camden", True, True, 22.5, 23.0),
            ("Newark", True, False, 10.0, None),
            ("Paterson", False, True, None, 5.0),
        ),
        ["region"],
    )
    assert [c.status for c in cells] == ["differ", "dashboard_only", "cube_only"]


def test_keys_are_trimmed_in_the_join():
    sql = compare.cell_sql(_sheet(), "SELECT 1", compare.cube_columns(_sheet()))
    assert "TRIM(CAST(d.region AS STRING))" in sql
    assert "TRIM(CAST(c.region AS STRING))" in sql


def test_no_cube_reserved_word_as_a_name():
    sql = compare.cell_sql(_sheet(), "SELECT 1", compare.cube_columns(_sheet()))
    assert " cube " not in sql.lower().replace("cube_side", "")


def test_no_rows_on_one_side_is_reported_not_raised():
    cells = compare.cells(_result(("Camden", True, False, 1.0, None)), ["region"])
    summary = compare.summary(cells)
    assert summary["no_cube_rows"] == 1
    assert compare.summary([])["no_dashboard_rows"] == 1


def test_group_by_adds_filter_column_to_both_sides():
    grade = _sheet().filters[0]
    query = compare.cube_query(_sheet(), group_by=[grade])
    assert f"{V}.grade_level" in query["dimensions"]
    cols = compare.cube_columns(_sheet(), group_by=[grade])
    assert cols["grade_level"] == f"{V}__grade_level"
    sql = compare.cell_sql(_sheet(), "SELECT 1", cols, group_by=[grade])
    assert "SELECT region, grade_level, AVG(x)" in sql
    assert "TRIM(CAST(d.grade_level AS STRING))" in sql


def test_filter_values_reach_both_sides():
    grade = _sheet().filters[0]
    query = compare.cube_query(_sheet(), values={"Grade Level": [3, 4]})
    assert {
        "member": f"{V}.grade_level",
        "operator": "equals",
        "values": ["3", "4"],
    } in (query["filters"])
    where = compare.dash_where(_sheet(), {"Grade Level": [3, 4]})
    assert where == "CAST(grade_level AS STRING) IN ('3', '4')"
    assert grade.member  # mapped filters only


def _with_default():
    sheet = _sheet()
    sheet.filters[0] = dashfile.FilterMap(
        "Grade Level", "grade_level", f"{V}.grade_level", [3, 4]
    )
    return sheet


def test_defaults_apply_to_both_sides():
    values = compare.effective_values(_with_default())
    assert values == {"Grade Level": [3, 4]}
    assert "CAST(grade_level AS STRING) IN ('3', '4')" in compare.dash_where(
        _with_default(), values
    )


def test_filter_under_test_drops_its_default():
    assert compare.effective_values(_with_default(), testing="Grade Level") == {}


def test_overrides_replace_defaults():
    values = compare.effective_values(_with_default(), {"Grade Level": ["5"]})
    assert values == {"Grade Level": ["5"]}


def test_rounding_is_numeric_like_python():
    sql = compare.cell_sql(_sheet(), "SELECT 1", compare.cube_columns(_sheet()))
    assert "ROUND(CAST(d.value AS NUMERIC) * 100, 1)" in sql
    ban = dataclasses.replace(_sheet(), decimals=0)
    assert compare.display(0.285, ban) == 29.0
    assert compare.display(None, ban) is None


def test_sheet_with_no_dimensions_builds_valid_sql():
    ban = dataclasses.replace(
        _sheet(),
        keys=[],
        cube_query={"measures": [f"{V}.pct_aimline_meeting"]},
        sql="SELECT AVG(x) AS value FROM t WHERE {where}{dims}",
    )
    sql = compare.cell_sql(ban, "SELECT 1", compare.cube_columns(ban))
    assert "SELECT ," not in sql and "SELECT  ," not in sql
    assert "ON TRUE" in sql


def test_filter_on_a_key_column_is_not_added_twice():
    region = dashfile.FilterMap("Region", "region", f"{V}.region_name", None)
    sheet = dataclasses.replace(_sheet(), filters=[region])
    assert compare.extra_groupings(sheet, [region]) == []
    query = compare.cube_query(sheet, group_by=[region])
    assert query["dimensions"].count(f"{V}.region_name") == 1
    assert "{dims}" not in compare.fill(sheet, group_by=[region])
    assert "region, region" not in compare.fill(sheet, group_by=[region])


def _with_exclusion():
    sheet = _sheet()
    sheet.filters[0] = dashfile.FilterMap(
        "Grade Level", "grade_level", f"{V}.grade_level", ["K", None], exclude=True
    )
    return sheet


def test_exclusive_default_applies_as_not_in_on_both_sides():
    sheet = _with_exclusion()
    excl = compare.effective_exclusions(sheet)
    assert excl == {"Grade Level": ["K", None]}
    where = compare.dash_where(sheet, {}, excl)
    assert where == (
        "(grade_level IS NOT NULL AND CAST(grade_level AS STRING) NOT IN ('K'))"
    )
    query = compare.cube_query(sheet, exclude=excl)
    assert {
        "member": f"{V}.grade_level",
        "operator": "notEquals",
        "values": ["K"],
    } in query["filters"]
    assert {"member": f"{V}.grade_level", "operator": "set"} in query["filters"]


def test_a_chosen_value_replaces_an_exclusion():
    sheet = _with_exclusion()
    assert compare.effective_exclusions(sheet, {"Grade Level": ["3"]}) == {}
    assert compare.effective_exclusions(sheet, testing="Grade Level") == {}
    assert compare.effective_values(sheet) == {}


def test_a_blank_filter_value_is_null_on_both_sides():
    sheet = _sheet()
    where = compare.dash_where(sheet, {"Grade Level": ["3", None]})
    assert where == "(grade_level IS NULL OR CAST(grade_level AS STRING) IN ('3'))"
    assert compare.dash_where(sheet, {"Grade Level": [None]}) == "(grade_level IS NULL)"
    query = compare.cube_query(sheet, values={"Grade Level": ["3", None]})
    assert {
        "or": [
            {"member": f"{V}.grade_level", "operator": "equals", "values": ["3"]},
            {"member": f"{V}.grade_level", "operator": "notSet"},
        ]
    } in query["filters"]
    only_null = compare.cube_query(sheet, values={"Grade Level": [None]})
    assert {"member": f"{V}.grade_level", "operator": "notSet"} in only_null["filters"]


PRUNE = [{"table": "kipptaf_marts.fct_x", "column": "assessment_date_key"}]


def test_prune_limits_the_fact_to_one_academic_year():
    sql = (
        "SELECT a FROM `teamster-332318`.`kipptaf_marts`.`fct_x` AS f "
        "JOIN kipptaf_marts.fct_x g ON 1=1"
    )
    out = compare.prune(sql, PRUNE, 2026)
    assert (
        out.count(
            "WHERE assessment_date_key BETWEEN DATE '2026-07-01' AND DATE '2027-06-30'"
        )
        == 2
    )
    assert "`kipptaf_marts`.`fct_x` AS f" not in out


def test_prune_leaves_other_tables_alone():
    sql = "SELECT a FROM kipptaf_marts.fct_x_other"
    assert compare.prune(sql, PRUNE, 2026) == sql


def test_year_in_effect_needs_exactly_one_year():
    assert compare.year_in_effect({"Academic Year": ["2026"]}, "Academic Year") == 2026
    assert (
        compare.year_in_effect({"Academic Year": ["2025", "2026"]}, "Academic Year")
        is None
    )
    assert compare.year_in_effect({}, "Academic Year") is None


def test_display_casts_to_numeric_first_like_bigquery():
    # AVG over FLOAT64 gives 2.4999999999999996 for a true 2.5; BigQuery's
    # NUMERIC cast keeps 9 decimals, so the comparison query reads 3.
    sheet = _sheet(decimals=0, percent=False)
    assert compare.display(2.4999999999999996, sheet) == 3.0


def test_exclusive_default_without_null_keeps_null_rows_on_the_dashboard_side():
    sheet = _sheet()
    sheet.filters[0] = dashfile.FilterMap(
        "Grade Level", "grade_level", f"{V}.grade_level", ["K"], exclude=True
    )
    excl = compare.effective_exclusions(sheet)
    assert compare.dash_where(sheet, {}, excl) == (
        "(grade_level IS NULL OR CAST(grade_level AS STRING) NOT IN ('K'))"
    )


def test_zero_is_blank_sheet_reads_zero_against_blank_as_a_match():
    cells = compare.cells(
        _result(("Camden", True, True, None, 0.0), ("Miami", True, True, 1.0, 0.0)),
        ["region"],
        zero_is_blank=True,
    )
    assert [c.status for c in cells] == ["match", "differ"]


def test_current_academic_year_starts_on_july_1():
    from datetime import date

    assert compare.current_academic_year(date(2026, 12, 22)) == 2026
    assert compare.current_academic_year(date(2027, 6, 30)) == 2026
    assert compare.current_academic_year(date(2027, 7, 1)) == 2027


def test_year_filter_with_no_values_starts_at_the_current_year():
    from datetime import date

    sheet = _sheet(
        filters=[
            dashfile.FilterMap("Academic Year", "academic_year", f"{V}.academic_year")
        ]
    )
    values = compare.effective_values(
        sheet, year_filter="Academic Year", today=date(2026, 12, 22)
    )
    assert values == {"Academic Year": ["2026"]}


def test_a_filter_with_no_values_starts_at_every_value():
    from datetime import date

    sheet = _sheet(
        filters=[dashfile.FilterMap("Grade Level", "grade_level", f"{V}.grade_level")]
    )
    values = compare.effective_values(
        sheet, year_filter="Academic Year", today=date(2026, 12, 22)
    )
    assert values == {}


def test_with_no_date_the_year_is_dbts_current_academic_year(monkeypatch):
    monkeypatch.setattr(compare, "dbt_academic_year", lambda: 1999)
    sheet = _sheet(
        filters=[
            dashfile.FilterMap("Academic Year", "academic_year", f"{V}.academic_year")
        ]
    )
    assert compare.effective_values(sheet, year_filter="Academic Year") == {
        "Academic Year": ["1999"]
    }


def test_dbt_academic_year_reads_the_project_var():
    from pathlib import Path

    import yaml

    project = Path(__file__).resolve().parents[3] / "src/dbt/kipptaf/dbt_project.yml"
    want = int(yaml.safe_load(project.read_text())["vars"]["current_academic_year"])
    assert compare.dbt_academic_year() == want
