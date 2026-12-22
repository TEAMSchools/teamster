import dataclasses

# trunk-ignore(pyright/reportMissingImports): registered by conftest.py
from cube_match import dashfile


def _sheet(**changes):
    base = dashfile.Sheet(
        name="Region Overview PM Aim - BAN 1",
        measure="pct_aimline_meeting",
        cube_query={
            "measures": ["v.pct_aimline_meeting"],
            "dimensions": ["v.region_name"],
        },
        sql="SELECT region{dims}, 0.2 AS value FROM t WHERE {where} GROUP BY region{dims}",
        keys=["region"],
        decimals=1,
        percent=True,
        filters=[
            dashfile.FilterMap("Region", "region", "v.region_name", None),
            dashfile.FilterMap("Has IEP", "iep_status", None, None),
        ],
        formulas=[
            dashfile.Formula(
                number="BAN 1 - Rate",
                dashboard="Aimline students meeting aimline over aimline students",
                cube="pct_aimline_meeting",
                confirmed_on="2026-12-17",
                workbook_published="2026-12-16T10:10:29+00:00",
                member_fingerprints={"v.pct_aimline_meeting": "abc123"},
            )
        ],
        rows_sql="SELECT region, student_number FROM t",
        student_column="student_number",
        cube_rows_query={"dimensions": ["v.region_name", "v.student"]},
        student_member="v.student",
    )
    return dataclasses.replace(base, **changes)


def _rule(**changes):
    base = dashfile.Rule(
        id="self-contained",
        text="The dashboard counts students whose only enrollment is self-contained; Cube does not.",
        higher="dashboard",
        students="SELECT student_number AS student FROM kipptaf_students.x WHERE is_self_contained",
        expected=(20, 40),
        kind="deliberate",
        task=None,
        sheets=["Region Overview PM Aim - BAN 1"],
    )
    return dataclasses.replace(base, **changes)


def _dashboard(**changes):
    base = dashfile.Dashboard(
        key="lit_dashboard",
        workbook="72b16a4a-b3a9-47e5-bdff-ae641d9ee9e6",
        views=["student_assessment_expectations_view"],
        owner_role="Teaching & Learning",
        # trunk-ignore(gitleaks/asana-client-id): a test fixture task id, not a secret
        asana_task="1213823922716082",
        raw_members={
            "student_assessment_expectations_view": "student_assessment_expectations_view.assessment_expectation_key"
        },
        sheets=[_sheet()],
        rules=[_rule()],
    )
    return dataclasses.replace(base, **changes)


def test_round_trip(tmp_path):
    path = tmp_path / "lit_dashboard.yml"
    d = _dashboard()
    dashfile.save(d, path)
    assert dashfile.load(path) == d


def test_a_clean_file_has_no_problems():
    assert dashfile.validate(_dashboard()) == []


def test_rule_without_task_is_a_problem_unless_deliberate():
    d = _dashboard(rules=[_rule(kind="dashboard_fix", task=None)])
    assert any("task" in p for p in dashfile.validate(d))
    assert dashfile.validate(_dashboard(rules=[_rule(kind="deliberate")])) == []


def test_rule_query_must_not_hold_digits_like_an_id():
    d = _dashboard(
        rules=[_rule(students="SELECT 1 AS student WHERE student_number = 1234567")]
    )
    assert any("digits" in p for p in dashfile.validate(d))


def test_owner_role_not_an_email():
    d = _dashboard(owner_role="someone@apps.example.org")
    assert any("role" in p for p in dashfile.validate(d))


def test_sheet_keys_must_match_its_cube_query_dimensions_count():
    sheet = _sheet(
        cube_query={
            "measures": ["v.m"],
            "dimensions": ["v.region_name", "v.grade_level", "v.school"],
        }
    )
    assert any("keys" in p for p in dashfile.validate(_dashboard(sheets=[sheet])))


def test_skipped_sheet_needs_no_queries():
    sheet = dashfile.Sheet.skipped(
        "Sight Words Overview", "Cube has no sight words view"
    )
    assert dashfile.validate(_dashboard(sheets=[sheet], rules=[])) == []


def test_sheet_sql_needs_both_slots():
    sheet = _sheet(sql="SELECT region, 0.2 AS value FROM t GROUP BY region")
    problems = dashfile.validate(_dashboard(sheets=[sheet]))
    assert any("{where}" in p for p in problems)
    assert any("{dims}" in p for p in problems)


def test_student_rows_must_list_every_key_before_the_student():
    sheet = _sheet(
        keys=["region"],
        cube_rows_query={"dimensions": ["v.student", "v.region_name"]},
    )
    problems = dashfile.validate(_dashboard(sheets=[sheet]))
    assert any("cube_rows_query" in p and "before" in p for p in problems)


def test_zero_is_blank_is_refused_on_a_percent_sheet():
    d = _dashboard()
    d.sheets[0] = dataclasses.replace(d.sheets[0], zero_is_blank=True, percent=True)
    assert any("zero_is_blank" in p for p in dashfile.validate(d))


def test_not_needed_needs_a_reason():
    sheet = _sheet(
        filters=[
            dashfile.FilterMap("Granularity", None, None, missing_in_cube="not_needed")
        ]
    )
    assert any("reason" in p for p in dashfile.validate(_dashboard(sheets=[sheet])))


def test_not_needed_on_a_filter_with_a_member_is_refused():
    sheet = _sheet(
        filters=[
            dashfile.FilterMap(
                "Region",
                "region",
                "v.region_name",
                missing_in_cube="not_needed",
                reason="Tableau only",
            )
        ]
    )
    assert any("member" in p for p in dashfile.validate(_dashboard(sheets=[sheet])))
