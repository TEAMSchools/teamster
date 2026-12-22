import dataclasses
from datetime import UTC, datetime

# trunk-ignore(pyright/reportMissingImports): registered by conftest.py
from cube_match import dashfile, report, rules, run
from cube_match.compare import Cell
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
    host = "fake.cube"

    def __init__(self, fail=False, member_text="X", capped=False):
        self.fail = fail
        self.member_text = member_text
        self.capped = capped

    def members(self):
        return {f"{V}.pct": {"kind": "measure", "type": "number"}}

    def member_fingerprint(self, member, kind):
        return self.member_text

    def compile(self, query, raw_member=None):
        if self.fail:
            raise CubeError("Cube GET /sql: member not found")
        return Compiled("SELECT * FROM kipptaf_marts.fct")

    def load(self, query):
        rows = [{f"{V}.region_name": k, f"{V}.pct": 0.5} for k in ("Camden", "Newark")]
        return Loaded(rows, None, [], capped=self.capped)


class FakeWarehouse:
    """Answers by the shape of the SQL it is given."""

    def __init__(
        self,
        differ=False,
        rule_students=(),
        filter_differ=False,
        camden_diff=False,
        students_per_combo=40,
        empty=False,
    ):
        self.differ = differ
        self.rule_students = list(rule_students)
        self.filter_differ = filter_differ
        self.camden_diff = camden_diff
        self.students_per_combo = students_per_combo
        self.empty = empty

    def tables_in(self, sql):
        return []

    def modified(self, tables):
        return {}

    def run(self, sql):
        is_filter = "SELECT region, grade_level" in sql
        if "WITH dash AS" in sql:
            if self.empty:
                return QueryResult([], 1000, 0.1)
            off = self.differ or (self.filter_differ and is_filter)
            rows = [
                {
                    "region": k,
                    "grade_level": "3",
                    "academic_year": "2026",
                    "in_dash": True,
                    "in_cube": True,
                    "dash_value": 50.0,
                    "cube_value": 60.0 if (off and k == "Newark") else 50.0,
                }
                for k in ("Camden", "Newark")
            ]
            return QueryResult(rows, 1000, 0.1)
        if "kind IS NOT NULL" in sql:
            rows = []
            filtered = "grade_level AS STRING) IN" in sql
            if self.differ or (self.filter_differ and filtered):
                rows += [
                    {"region": "Newark", "student": s, "kind": "dashboard_only"}
                    for s in ("s1", "s2", "s3", "s4", "s5", "s6", "s7")
                ]
            if self.camden_diff:
                rows.append({"region": "Camden", "student": "s1", "kind": "cube_only"})
            return QueryResult(rows, 10, 0.1)
        if "COUNT(DISTINCT" in sql:
            return QueryResult([{"n": self.students_per_combo}], 10, 0.1)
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
        _dashboard(),
        FakeCube(),
        FakeWarehouse(),
        PUBLISHED,
        "production",
        seed=1,
        published_sheets=["BAN 1"],
    )
    assert r.steps_reached == 7
    assert report.validated(r) is True


def test_a_published_sheet_missing_from_the_file_blocks_validation():
    r = run.run(
        _dashboard(),
        FakeCube(),
        FakeWarehouse(),
        PUBLISHED,
        "production",
        seed=1,
        published_sheets=["BAN 1", "Roster"],
    )
    assert ("Roster", "not in the dashboard file") in r.not_checked
    assert {"where": "Roster", "why": "not in the dashboard file"} in (
        report.result_json(r)["not_checked"]
    )
    assert report.validated(r) is False


def test_published_sheets_not_read_blocks_validation():
    r = run.run(
        _dashboard(), FakeCube(), FakeWarehouse(), PUBLISHED, "production", seed=1
    )
    assert ("sheets", "Tableau error: published sheets not read") in r.not_checked
    assert report.validated(r) is False


def test_a_sheet_listed_by_its_worksheet_covers_that_sheet():
    d = _dashboard(sheets=[_sheet(name="BAN 1 (BOY to MOY)", worksheet="BAN 1")])
    r = run.run(
        d,
        FakeCube(),
        FakeWarehouse(),
        PUBLISHED,
        "production",
        seed=1,
        published_sheets=["BAN 1"],
    )
    assert not [n for n in r.not_checked if "dashboard file" in n[1]]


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
    assert "workbook_published: 2026-12-16T10:00:00+00:00" in report.render(r)


def test_report_says_missing_in_cube():
    r = run.run(
        _dashboard(), FakeCube(), FakeWarehouse(), PUBLISHED, "production", seed=1
    )
    assert "Missing in Cube: Has IEP" in report.render(r)
    assert "Cube can't filter by" not in report.render(r)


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


def _sc_rule(**changes):
    base = dict(
        id="sc",
        text="Self-contained students: the dashboard counts them, Cube does not.",
        higher="dashboard",
        students="SELECT student_number AS student FROM kipptaf_students.x",
        expected=(5, 10),
        kind="deliberate",
        task=None,
        sheets=["BAN 1"],
    )
    base.update(changes)
    return dashfile.Rule(**base)


SEVEN = [f"s{i}" for i in range(1, 8)]


def test_filter_differences_block_validation():
    r = run.run(
        _dashboard(),
        FakeCube(),
        FakeWarehouse(filter_differ=True),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert r.filters["BAN 1"]["Grade Level"] == 1
    assert report.validated(r) is False


def test_filter_difference_covered_by_a_rule_validates():
    r = run.run(
        _dashboard(rules=[_sc_rule()]),
        FakeCube(),
        FakeWarehouse(filter_differ=True, rule_students=SEVEN),
        PUBLISHED,
        "production",
        seed=1,
        published_sheets=["BAN 1"],
    )
    assert r.filters["BAN 1"]["Grade Level"] == 0
    assert report.validated(r) is True


def test_matching_cell_with_a_covered_student_still_validates():
    r = run.run(
        _dashboard(rules=[_sc_rule(expected=(1, 10), higher="cube")]),
        FakeCube(),
        FakeWarehouse(camden_diff=True, rule_students=["s1"]),
        PUBLISHED,
        "production",
        seed=1,
        published_sheets=["BAN 1"],
    )
    assert r.matching_hidden == 0
    assert report.validated(r) is True


def test_too_few_combinations_checked_does_not_validate():
    sheet = _sheet()
    sheet.filters.append(
        dashfile.FilterMap("Region", "region", f"{V}.region_name", None)
    )
    r = run.run(
        _dashboard(sheets=[sheet]),
        FakeCube(),
        FakeWarehouse(students_per_combo=4),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert r.combos_checked == 0
    assert report.validated(r) is False
    assert "combinations" in report.render(r)


def test_no_live_sheets_does_not_validate():
    d = _dashboard(sheets=[dashfile.Sheet.skipped("Sight Words", "no Cube view")])
    r = run.run(d, FakeCube(), FakeWarehouse(), PUBLISHED, "production", seed=1)
    assert report.validated(r) is False
    assert "Sight Words: skipped (no Cube view)" in report.render(r)


def test_sheet_without_formulas_does_not_validate():
    d = _dashboard(sheets=[_sheet(formulas=[])])
    r = run.run(d, FakeCube(), FakeWarehouse(), PUBLISHED, "production", seed=1)
    assert report.validated(r) is False


def test_both_sides_empty_does_not_validate():
    r = run.run(
        _dashboard(),
        FakeCube(),
        FakeWarehouse(empty=True),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert report.validated(r) is False


def test_rule_outside_its_range_blocks_validation():
    r = run.run(
        _dashboard(rules=[_sc_rule(expected=(20, 40))]),
        FakeCube(),
        FakeWarehouse(differ=True, rule_students=SEVEN),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert r.unexplained["BAN 1"] == 0
    assert report.validated(r) is False


def test_unread_workbook_date_is_reported_not_fatal():
    r = run.run(_dashboard(), FakeCube(), FakeWarehouse(), None, "production", seed=1)
    assert r.steps_reached == 7
    assert report.validated(r) is False


def test_report_prints_current_fingerprints_to_record():
    r = run.run(
        _dashboard(),
        FakeCube(member_text="fp-new"),
        FakeWarehouse(),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert r.fingerprints == {f"{V}.pct": "fp-new"}
    assert f"{V}.pct: fp-new" in report.render(r)


def test_result_json_writes_no_rows_as_true_or_false():
    r = run.run(
        _dashboard(),
        FakeCube(),
        FakeWarehouse(empty=True),
        PUBLISHED,
        "production",
        seed=1,
    )
    default = report.result_json(r)["sheets"]["BAN 1"]["default"]
    assert default["no_dashboard_rows"] is True
    assert default["no_cube_rows"] is True


def test_parallel_run_finds_the_same_as_a_serial_run():
    serial = run.run(
        _dashboard(rules=[_sc_rule()]),
        FakeCube(),
        FakeWarehouse(filter_differ=True, rule_students=SEVEN),
        PUBLISHED,
        "production",
        seed=1,
        workers=1,
    )
    parallel = run.run(
        _dashboard(rules=[_sc_rule()]),
        FakeCube(),
        FakeWarehouse(filter_differ=True, rule_students=SEVEN),
        PUBLISHED,
        "production",
        seed=1,
        workers=6,
    )
    assert report.result_json(serial) | {"checked_at": "", "seconds": 0} == (
        report.result_json(parallel) | {"checked_at": "", "seconds": 0}
    )


def test_served_numbers_use_the_sheets_default_filters():
    seen = []

    class RecordingCube(FakeCube):
        def load(self, query):
            seen.append(query)
            return super().load(query)

    sheet = _sheet()
    sheet.filters[0] = dashfile.FilterMap(
        "Grade Level", "grade_level", f"{V}.grade_level", ["3"]
    )
    run.run(
        _dashboard(sheets=[sheet]),
        RecordingCube(),
        FakeWarehouse(),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert {
        "member": f"{V}.grade_level",
        "operator": "equals",
        "values": ["3"],
    } in seen[0]["filters"]


class PruneAwareWarehouse(FakeWarehouse):
    """Answers a pruned query like the real one, or differently when told."""

    def __init__(self, pruned_differs=False, **kw):
        super().__init__(**kw)
        self.pruned_differs = pruned_differs
        self.pruned_queries = 0

    def run(self, sql):
        out = super().run(sql)
        if "BETWEEN DATE" in sql and "WITH dash AS" in sql:
            self.pruned_queries += 1
            if self.pruned_differs:
                for row in out.rows:
                    row["cube_value"] = 99.0
        return out


def _pruned_dashboard():
    sheet = _sheet()
    sheet.filters[0] = dashfile.FilterMap(
        "Grade Level", "grade_level", f"{V}.grade_level", None
    )
    sheet.filters.append(
        dashfile.FilterMap(
            "Academic Year", "academic_year", f"{V}.academic_year", ["2026"]
        )
    )
    d = _dashboard(sheets=[sheet])
    d.prune = [{"table": "kipptaf_marts.fct", "column": "assessment_date_key"}]
    return d


def test_pruning_is_used_once_the_default_proves_it_equal():
    wh = PruneAwareWarehouse()
    r = run.run(
        _pruned_dashboard(),
        FakeCube(),
        wh,
        PUBLISHED,
        "production",
        seed=1,
        published_sheets=["BAN 1"],
    )
    assert r.pruned == {"BAN 1": True}
    assert wh.pruned_queries > 1
    assert report.validated(r) is True


def test_pruning_is_dropped_when_the_default_disagrees():
    wh = PruneAwareWarehouse(pruned_differs=True)
    r = run.run(_pruned_dashboard(), FakeCube(), wh, PUBLISHED, "production", seed=1)
    assert r.pruned == {"BAN 1": False}
    assert wh.pruned_queries == 1
    assert "BAN 1: pruned to one year gave different cells" in report.render(r)


def test_pruning_guard_ignores_row_order():
    class Shuffled(PruneAwareWarehouse):
        def run(self, sql):
            out = super().run(sql)
            if "BETWEEN DATE" in sql and "WITH dash AS" in sql:
                out.rows.reverse()
            return out

    r = run.run(
        _pruned_dashboard(), FakeCube(), Shuffled(), PUBLISHED, "production", seed=1
    )
    assert r.pruned == {"BAN 1": True}


def test_no_guard_when_the_sql_reads_no_pruned_fact():
    class NoFact(FakeCube):
        def compile(self, query, raw_member=None):
            from cube_match.cube import Compiled

            return Compiled("SELECT * FROM kipptaf_marts.dim_goals")

    wh = PruneAwareWarehouse()
    r = run.run(_pruned_dashboard(), NoFact(), wh, PUBLISHED, "production", seed=1)
    assert r.pruned == {}
    assert wh.pruned_queries == 0


def test_report_shows_which_filter_values_and_combinations_differ():
    r = run.run(
        _dashboard(),
        FakeCube(),
        FakeWarehouse(filter_differ=True),
        PUBLISHED,
        "production",
        seed=1,
    )
    text = report.render(r)
    assert "Grade Level = 3" in text
    assert "Newark" in text
    assert "dashboard 50.0, Cube 60.0" in text
    assert "Newark" not in str(report.result_json(r))


def test_a_blank_filter_group_only_cube_has_is_not_a_difference():
    class BlankGroup(FakeWarehouse):
        def run(self, sql):
            out = super().run(sql)
            if "WITH dash AS" in sql and "SELECT region, grade_level" in sql:
                out.rows.append(
                    {
                        "region": "Camden",
                        "grade_level": None,
                        "academic_year": "2026",
                        "in_dash": False,
                        "in_cube": True,
                        "dash_value": None,
                        "cube_value": 5.0,
                    }
                )
            return out

    r = run.run(_dashboard(), FakeCube(), BlankGroup(), PUBLISHED, "production", seed=1)
    assert r.filters["BAN 1"]["Grade Level"] == 0


def test_one_student_comparison_per_filter_not_per_value():
    class Counting(FakeWarehouse):
        diff_queries = 0

        def run(self, sql):
            if "kind IS NOT NULL" in sql and "grade_level" in sql:
                Counting.diff_queries += 1
            return super().run(sql)

    sheet = _sheet()
    sheet.rows_sql = (
        "SELECT region, student_number{dims} FROM kipptaf_tableau.t WHERE {where}"
    )

    class ManyValues(Counting):
        def run(self, sql):
            out = super().run(sql)
            if "WITH dash AS" in sql and "SELECT region, grade_level" in sql:
                out.rows = [
                    dict(r, grade_level=g, cube_value=60.0)
                    for g in ("3", "4", "5")
                    for r in out.rows
                ]
            return out

    run.run(
        _dashboard(sheets=[sheet]),
        FakeCube(),
        ManyValues(),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert Counting.diff_queries == 1


def test_combination_student_count_fills_the_dims_slot():
    seen = []

    class Recording(FakeWarehouse):
        def run(self, sql):
            seen.append(sql)
            return super().run(sql)

    sheet = _sheet()
    sheet.rows_sql = (
        "SELECT region, student_number{dims} FROM kipptaf_tableau.t WHERE {where}"
    )
    sheet.filters.append(
        dashfile.FilterMap("Region", "region", f"{V}.region_name", None)
    )
    run.run(
        _dashboard(sheets=[sheet]),
        FakeCube(),
        Recording(),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert not any("{dims}" in s for s in seen)


def test_report_breaks_cost_down_by_step():
    sheet = _sheet()
    sheet.filters.append(
        dashfile.FilterMap("Region", "region", f"{V}.region_name", None)
    )
    r = run.run(
        _dashboard(sheets=[sheet]),
        FakeCube(),
        FakeWarehouse(),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert set(r.cost_by) >= {"default cells", "filters", "combinations"}
    assert "Cost by step" in report.render(r)


def _clean_run():
    return run.run(
        _dashboard(),
        FakeCube(),
        FakeWarehouse(),
        PUBLISHED,
        "production",
        seed=1,
        published_sheets=["BAN 1"],
    )


def test_a_no_cube_rows_sheet_a_rule_fully_explains_still_validates():
    r = _clean_run()
    r.default["BAN 1"].update(match=0, dashboard_only=2, no_cube_rows=1)
    r.unexplained["BAN 1"] = 0
    assert report.validated(r) is True


def test_a_no_cube_rows_sheet_nothing_explains_does_not_validate():
    r = _clean_run()
    r.default["BAN 1"].update(match=0, dashboard_only=2, no_cube_rows=1)
    r.unexplained["BAN 1"] = 2
    assert report.validated(r) is False


def test_an_empty_sheet_on_both_sides_does_not_validate():
    r = _clean_run()
    r.default["BAN 1"].update(match=0, no_cube_rows=1, no_dashboard_rows=1)
    r.unexplained["BAN 1"] = 0
    assert report.validated(r) is False


def test_sheet_fingerprints_reach_freshness_and_the_report():
    d = _dashboard()
    for f in d.sheets[0].formulas:
        f.workbook_fingerprint = "same"
    r = run.run(
        d,
        FakeCube(),
        FakeWarehouse(),
        datetime(2030, 1, 1, tzinfo=UTC),
        "production",
        seed=1,
        published_sheets=["BAN 1"],
        sheet_fingerprints={"BAN 1": "same"},
    )
    assert r.to_reconfirm == []
    assert r.sheet_fingerprints == {"BAN 1": "same"}


def test_combinations_too_small_to_check_are_named_in_the_report():
    sheet = _sheet()
    sheet.filters.append(
        dashfile.FilterMap("Region", "region", f"{V}.region_name", None)
    )
    r = run.run(
        _dashboard(sheets=[sheet]),
        FakeCube(),
        FakeWarehouse(students_per_combo=4),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert r.combos_small == r.combos_target > 0
    assert "fewer than 10 students" in report.render(r)


def test_a_capped_served_answer_is_not_checked_and_blocks_validated():
    r = run.run(
        _dashboard(),
        FakeCube(capped=True),
        FakeWarehouse(),
        PUBLISHED,
        "production",
        seed=1,
        published_sheets=["BAN 1"],
    )
    assert any("50,000 rows" in why for _, why in r.not_checked)
    assert report.validated(r) is False


def test_a_partial_run_never_validates():
    kwargs = dict(seed=1, published_sheets=["BAN 1"])
    whole = run.run(
        _dashboard(rules=[_sc_rule(expected=(1, 10), higher="cube")]),
        FakeCube(),
        FakeWarehouse(camden_diff=True, rule_students=["s1"]),
        PUBLISHED,
        "production",
        **kwargs,
    )
    assert report.validated(whole) is True
    part = run.run(
        _dashboard(rules=[_sc_rule(expected=(1, 10), higher="cube")]),
        FakeCube(),
        FakeWarehouse(camden_diff=True, rule_students=["s1"]),
        PUBLISHED,
        "production",
        partial=True,
        **kwargs,
    )
    assert report.validated(part) is False
    assert (
        "sheets",
        "partial run: only the named sheets were checked",
    ) in part.not_checked


def test_a_pruned_query_that_errors_falls_back_to_unpruned():
    class Broken(PruneAwareWarehouse):
        def run(self, sql):
            if "BETWEEN DATE" in sql and "WITH dash AS" in sql:
                raise RuntimeError("No matching signature for operator BETWEEN")
            return super().run(sql)

    r = run.run(
        _pruned_dashboard(), FakeCube(), Broken(), PUBLISHED, "production", seed=1
    )
    assert r.pruned == {"BAN 1": False}
    assert "BAN 1" in r.default
    assert not any(name == "BAN 1" for name, _ in r.not_checked)


def test_a_combination_does_not_size_a_rule():
    d = _dashboard(rules=[_sc_rule(higher="cube")])
    ctx = run._Ctx(d, None, None, run.RunResult("lit", "production", "t"))
    ctx.applicable_students = lambda sheet: {"sc": {"s1", "s2"}}
    diffs = [rules.StudentDiff(("Camden",), s, "cube_only") for s in ("s1", "s2")]
    cell = Cell(("Camden",), 0.5, 0.6, "differ")
    ctx.explain(d.sheets[0], [cell], diffs, sized=False)
    assert ctx.rule_totals == {}
    ctx.explain(d.sheets[0], [cell], diffs)
    assert ctx.rule_totals["sc"].students == 2


def test_an_unlisted_published_filter_is_missing_in_cube_not_a_block():
    r = run.run(
        _dashboard(),
        FakeCube(),
        FakeWarehouse(),
        PUBLISHED,
        "production",
        seed=1,
        published_sheets=["BAN 1"],
        published_filters={
            "BAN 1": [{"caption": "School", "kind": "categorical", "values": None}]
        },
    )
    assert "School" in r.missing_in_cube["BAN 1"]
    assert not [n for n in r.not_checked if "School" in n[1]]
    assert report.validated(r) is True


def test_missing_in_cube_leaves_out_not_needed_filters():
    sheet = _sheet()
    sheet.filters.append(
        dashfile.FilterMap(
            "Granularity",
            None,
            None,
            missing_in_cube="not_needed",
            reason="Tableau only",
        )
    )
    r = run.run(
        _dashboard(sheets=[sheet]),
        FakeCube(),
        FakeWarehouse(),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert r.missing_in_cube["BAN 1"] == ["Has IEP"]


def test_matching_cells_are_drilled_only_on_sheets_with_student_sql():
    sheet = dataclasses.replace(_sheet(), rows_sql=None)
    r = run.run(
        _dashboard(sheets=[sheet]),
        FakeCube(),
        FakeWarehouse(),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert r.matching_checked == 0


def test_result_file_names_the_asana_dashboard_and_the_members_checked():
    r = run.run(
        _dashboard(), FakeCube(), FakeWarehouse(), PUBLISHED, "production", seed=1
    )
    out = report.result_json(r)
    assert out["asana_dashboard"] == _dashboard().asana_task
    sheet = _dashboard().sheets[0]
    expected = {*sheet.cube_query["measures"], *sheet.cube_query["dimensions"]}
    expected |= {f.member for f in sheet.filters if f.member}
    assert out["members"] == sorted(expected)


def test_result_file_records_the_cube_host_it_checked():
    r = run.run(
        _dashboard(), FakeCube(), FakeWarehouse(), PUBLISHED, "production", seed=1
    )
    assert report.result_json(r)["cube_host"] == "fake.cube"


def test_result_members_include_time_dimensions_and_query_filters():
    sheet = _sheet()
    sheet.cube_query = {
        **sheet.cube_query,
        "timeDimensions": [{"dimension": f"{V}.assessment_date"}],
        "filters": [
            {"member": f"{V}.assessment_type", "operator": "equals", "values": ["x"]}
        ],
    }
    r = run.run(
        _dashboard(sheets=[sheet]),
        FakeCube(),
        FakeWarehouse(),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert {f"{V}.assessment_date", f"{V}.assessment_type"} <= set(r.members)


def test_rule_hits_name_the_rule_that_covered_a_sheet():
    r = run.run(
        _dashboard(rules=[_sc_rule(expected=(5, 10))]),
        FakeCube(),
        FakeWarehouse(differ=True, rule_students=SEVEN),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert r.rule_hits == {"BAN 1": {"sc"}}


def test_a_clean_run_records_no_hits_or_hidden_cells():
    r = run.run(
        _dashboard(),
        FakeCube(),
        FakeWarehouse(),
        PUBLISHED,
        "production",
        seed=1,
        published_sheets=["BAN 1"],
    )
    assert r.rule_hits == {}
    assert r.combos_differing_by_sheet.get("BAN 1", 0) == 0
    assert r.matching_hidden_by_sheet.get("BAN 1", 0) == 0


def test_differing_combinations_are_counted_per_sheet():
    sheet = _sheet()
    sheet.filters.append(
        dashfile.FilterMap("Region", "region", f"{V}.region_name", None)
    )
    r = run.run(
        _dashboard(sheets=[sheet]),
        FakeCube(),
        FakeWarehouse(differ=True),
        PUBLISHED,
        "production",
        seed=1,
    )
    assert r.combos_differing > 0
    assert r.combos_differing_by_sheet["BAN 1"] == r.combos_differing
