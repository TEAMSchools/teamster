import dataclasses

# trunk-ignore(pyright/reportMissingImports): registered by conftest.py
from cube_match import dashfile, rules
from cube_match.compare import Cell

V = "student_assessment_expectations_view"


def _sheet():
    return dashfile.Sheet(
        name="BAN 1",
        measure="pct_aimline_meeting",
        cube_query={
            "measures": [f"{V}.pct_aimline_meeting"],
            "dimensions": [f"{V}.region_name"],
        },
        sql="SELECT region{dims}, 1 AS value FROM t WHERE {where} GROUP BY region{dims}",
        keys=["region"],
        decimals=1,
        percent=True,
        rows_sql="SELECT region, student_number, aimline_category AS value_1 FROM t WHERE {where}",
        student_column="student_number",
        cube_rows_query={
            "dimensions": [
                f"{V}.region_name",
                f"{V}.lea_student_identifier",
                f"{V}.progress_goal_category",
            ]
        },
        student_member=f"{V}.lea_student_identifier",
    )


def _rule(**changes):
    base = dashfile.Rule(
        id="self-contained",
        text="Only self-contained enrollment: the dashboard counts them, Cube does not.",
        higher="dashboard",
        students="SELECT student_number AS student FROM x WHERE is_self_contained",
        expected=(20, 40),
        kind="deliberate",
        task=None,
        sheets=["BAN 1"],
    )
    return dataclasses.replace(base, **changes)


def _cell(region):
    return Cell(key=(region,), dashboard=22.5, cube=23.0, status="differ")


def test_rows_diff_labels_each_kind():
    sql = rules.rows_diff_sql(_sheet(), "SELECT 1")
    assert (
        "'cube_only'" in sql and "'dashboard_only'" in sql and "'value_differs'" in sql
    )
    assert f"{V}__lea_student_identifier AS student" in sql
    assert f"{V}__progress_goal_category AS value_1" in sql
    assert "TRIM(CAST(d.student AS STRING))" in sql


def test_cell_explained_only_when_every_student_is_covered():
    diffs = [
        rules.StudentDiff(("Camden",), "s1", "dashboard_only"),
        rules.StudentDiff(("Camden",), "s2", "dashboard_only"),
        rules.StudentDiff(("Camden",), "s3", "dashboard_only"),
    ]
    left, results = rules.explain(
        _sheet(), [_cell("Camden")], diffs, [_rule()], {"self-contained": {"s1", "s2"}}
    )
    assert left == [_cell("Camden")]
    assert results[0].cells_explained == 0
    left, results = rules.explain(
        _sheet(),
        [_cell("Camden")],
        diffs,
        [_rule()],
        {"self-contained": {"s1", "s2", "s3"}},
    )
    assert left == []
    assert results[0].cells_explained == 1


def test_differing_cell_with_no_student_differences_stays_unexplained():
    left, _ = rules.explain(
        _sheet(), [_cell("Miami")], [], [_rule()], {"self-contained": set()}
    )
    assert left == [_cell("Miami")]


def test_rule_outside_expected_range_is_flagged():
    diffs = [
        rules.StudentDiff(("Camden",), f"s{i}", "dashboard_only") for i in range(55)
    ]
    _, results = rules.explain(
        _sheet(),
        [_cell("Camden")],
        diffs,
        [_rule()],
        {"self-contained": {f"s{i}" for i in range(55)}},
    )
    assert results[0].students == 55
    assert results[0].in_range is False


def test_rule_only_applies_to_its_sheets():
    diffs = [rules.StudentDiff(("Camden",), "s1", "dashboard_only")]
    left, results = rules.explain(
        _sheet(),
        [_cell("Camden")],
        diffs,
        [_rule(sheets=["Another Sheet"])],
        {"self-contained": {"s1"}},
    )
    assert left == [_cell("Camden")]
    assert results == []


def test_a_student_on_both_sides_is_never_one_sided():
    sql = rules.rows_diff_sql(_sheet(), "SELECT 1")
    assert "d.__present IS NULL THEN 'cube_only'" in sql
    assert "c.__present IS NULL THEN 'dashboard_only'" in sql


def test_rows_diff_carries_the_filter_column():
    grade = dashfile.FilterMap("Grade Level", "grade_level", f"{V}.grade_level", None)
    sheet = _sheet()
    sheet.rows_sql = "SELECT region, student_number{dims}, aimline_category AS value_1 FROM t WHERE {where}"
    sql = rules.rows_diff_sql(sheet, "SELECT 1", group_by=[grade])
    assert "student_number, grade_level" in sql
    assert f"{V}__grade_level AS grade_level" in sql
    assert "TRIM(CAST(d.grade_level AS STRING))" in sql


def test_rule_covers_only_differences_on_its_higher_side():
    diffs = [rules.StudentDiff(("Camden",), "s1", "cube_only")]
    left, results = rules.explain(
        _sheet(), [_cell("Camden")], diffs, [_rule()], {"self-contained": {"s1"}}
    )
    assert left == [_cell("Camden")]
    assert results[0].students == 0
    diffs = [rules.StudentDiff(("Camden",), "s1", "value_differs")]
    left, _ = rules.explain(
        _sheet(), [_cell("Camden")], diffs, [_rule()], {"self-contained": {"s1"}}
    )
    assert left == []
