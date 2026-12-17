from datetime import UTC, datetime

# trunk-ignore(pyright/reportMissingImports): registered by conftest.py
from cube_match import dashfile, report, run
from cube_match.cube import Compiled, CubeError, Loaded
from cube_match.warehouse import QueryResult

V = "v"
PUBLISHED = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)


def _sheet(name="BAN 1", **changes):
    base = dict(
        name=name,
        measure="pct",
        cube_query={"measures": [f"{V}.pct"], "dimensions": [f"{V}.region_name"]},
        sql="SELECT region{dims}, 1 AS value FROM kipptaf_tableau.t WHERE {where} GROUP BY region{dims}",
        keys=["region"],
        decimals=1,
        percent=True,
        filters=[
            dashfile.FilterMap("Grade Level", "grade_level", f"{V}.grade_level", None),
            dashfile.FilterMap("Has IEP", "iep_status", None, None),
        ],
        formulas=[
            dashfile.Formula(
                "BAN 1 - Rate",
                "a over b",
                "pct",
                "2026-12-17",
                PUBLISHED.isoformat(),
                {f"{V}.pct": "X"},
            )
        ],
        rows_sql="SELECT region, student_number FROM kipptaf_tableau.t WHERE {where}",
        student_column="student_number",
        cube_rows_query={"dimensions": [f"{V}.region_name", f"{V}.student"]},
        student_member=f"{V}.student",
    )
    base.update(changes)
    return dashfile.Sheet(**base)


def _dashboard(sheets=None, rules=None):
    return dashfile.Dashboard(
        key="lit",
        workbook="wb",
        views=[V],
        owner_role="Teaching & Learning",
        asana_task="1",
        raw_members={V: f"{V}.key"},
        sheets=sheets or [_sheet()],
        rules=rules or [],
    )


class FakeCube:
    def __init__(self, fail=False, member_text="X"):
        self.fail = fail
        self.member_text = member_text

    def members(self):
        return {
            f"{V}.pct": {
                "kind": "measure",
                "type": "number",
                "sql_text": self.member_text,
            }
        }

    def compile(self, query, raw_member=None):
        if self.fail:
            raise CubeError("Cube GET /sql: member not found")
        return Compiled("SELECT * FROM kipptaf_marts.fct")

    def load(self, query):
        rows = [{f"{V}.region_name": k, f"{V}.pct": 0.5} for k in ("Camden", "Newark")]
        return Loaded(rows, None, [])


class FakeWarehouse:
    """Answers by the shape of the SQL it is given."""

    def __init__(self, differ=False, rule_students=()):
        self.differ = differ
        self.rule_students = list(rule_students)

    def tables_in(self, sql):
        return []

    def modified(self, tables):
        return {}

    def run(self, sql):
        if "WITH dash AS" in sql:
            keys = ["Camden", "Newark"]
            cube_v = 60.0 if self.differ else 50.0
            rows = [
                {
                    "region": k,
                    "grade_level": "3",
                    "in_dash": True,
                    "in_cube": True,
                    "dash_value": 50.0,
                    "cube_value": cube_v if k == "Newark" else 50.0,
                }
                for k in keys
            ]
            return QueryResult(rows, 1000, 0.1)
        if "kind IS NOT NULL" in sql:
            rows = (
                [
                    {"region": "Newark", "student": s, "kind": "dashboard_only"}
                    for s in ("s1", "s2", "s3", "s4", "s5", "s6", "s7")
                ]
                if self.differ
                else []
            )
            return QueryResult(rows, 10, 0.1)
        if "COUNT(DISTINCT" in sql:
            return QueryResult([{"n": 40}], 10, 0.1)
        if "AS student" in sql:
            return QueryResult([{"student": s} for s in self.rule_students], 10, 0.1)
        return QueryResult([], 0, 0.0)


class Clock:
    def __init__(self, step):
        self.t = 0.0
        self.step = step

    def __call__(self):
        self.t += self.step
        return self.t


def test_a_clean_dashboard_is_validated():
    r = run.run(
        _dashboard(), FakeCube(), FakeWarehouse(), PUBLISHED, "production", seed=1
    )
    assert r.steps_reached == 7
    assert report.validated(r) is True


def test_steps_1_and_2_finish_past_budget():
    r = run.run(
        _dashboard(),
        FakeCube(),
        FakeWarehouse(),
        PUBLISHED,
        "production",
        budget_s=0,
        clock=Clock(step=100),
        seed=1,
    )
    assert r.steps_reached == 2
    assert r.default["BAN 1"]["match"] == 2
    assert "Grade Level" in r.filters["BAN 1"]
    assert report.validated(r) is False


def test_sheet_error_becomes_not_checked():
    r = run.run(
        _dashboard(),
        FakeCube(fail=True),
        FakeWarehouse(),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert r.not_checked[0][0] == "BAN 1"
    assert "member not found" in r.not_checked[0][1]


def test_rule_explains_a_difference_and_reports_its_size():
    rule = dashfile.Rule(
        id="sc",
        text="Self-contained students: the dashboard counts them, Cube does not.",
        higher="dashboard",
        students="SELECT student_number AS student FROM kipptaf_students.x",
        expected=(5, 10),
        kind="deliberate",
        task=None,
        sheets=["BAN 1"],
    )
    r = run.run(
        _dashboard(rules=[rule]),
        FakeCube(),
        FakeWarehouse(differ=True, rule_students=[f"s{i}" for i in range(1, 8)]),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert r.unexplained["BAN 1"] == 0
    assert r.rules[0].students == 7
    assert r.rules[0].in_range is True


def test_unexplained_difference_is_clustered_and_drilled():
    r = run.run(
        _dashboard(),
        FakeCube(),
        FakeWarehouse(differ=True),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert r.unexplained["BAN 1"] == 1
    assert r.clusters[0]["drill"]["dashboard_only"] == 7
    assert report.validated(r) is False


def test_result_json_masks_small_counts():
    rule = dashfile.Rule(
        id="sc",
        text="Self-contained students.",
        higher="dashboard",
        students="SELECT student_number AS student FROM kipptaf_students.x",
        expected=(5, 10),
        kind="deliberate",
        task=None,
        sheets=["BAN 1"],
    )
    r = run.run(
        _dashboard(rules=[rule]),
        FakeCube(),
        FakeWarehouse(differ=True, rule_students=[f"s{i}" for i in range(1, 8)]),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert report.result_json(r)["rules"][0]["students"] == "<10"


def test_result_json_holds_no_cell_keys():
    r = run.run(
        _dashboard(),
        FakeCube(),
        FakeWarehouse(differ=True),
        PUBLISHED,
        "production",
        seed=1,
    )
    text = str(report.result_json(r))
    assert "Newark" not in text
    assert "s1" not in text


def test_validated_false_with_formula_to_reconfirm():
    r = run.run(
        _dashboard(),
        FakeCube(member_text="CHANGED"),
        FakeWarehouse(),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert [f.number for f in r.to_reconfirm] == ["BAN 1 - Rate"]
    assert report.validated(r) is False


def test_report_names_unmapped_filters_as_cube_gaps():
    r = run.run(
        _dashboard(), FakeCube(), FakeWarehouse(), PUBLISHED, "production", seed=1
    )
    assert "Cube can't filter by Has IEP" in report.render(r)


def test_result_json_hides_in_range_when_students_are_masked():
    rule = dashfile.Rule(
        id="sc",
        text="Self-contained students.",
        higher="dashboard",
        students="SELECT student_number AS student FROM kipptaf_students.x",
        expected=(5, 8),
        kind="deliberate",
        task=None,
        sheets=["BAN 1"],
    )
    r = run.run(
        _dashboard(rules=[rule]),
        FakeCube(),
        FakeWarehouse(differ=True, rule_students=[f"s{i}" for i in range(1, 8)]),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert report.result_json(r)["rules"][0]["in_range"] is None


def test_result_json_writes_a_category_not_the_error_text():
    r = run.run(
        _dashboard(),
        FakeCube(fail=True),
        FakeWarehouse(),
        PUBLISHED,
        "production",
        seed=1,
    )
    entry = report.result_json(r)["not_checked"][0]
    assert entry == {"where": "BAN 1", "why": "Cube error"}
    assert "member not found" in report.render(r)
