# trunk-ignore(pyright/reportMissingImports): registered by conftest.py
from cube_match import dashfile, setup_sheets
from cube_match.tableau import SessionEnded
from cube_match.warehouse import QueryResult


def _sheet(name="BAN 1"):
    return dashfile.Sheet(
        name=name,
        measure="pct",
        cube_query={"measures": ["v.pct"], "dimensions": ["v.region_name"]},
        sql="SELECT region{dims}, AVG(x) AS value FROM t WHERE {where} GROUP BY region{dims}",
        keys=["region"],
        decimals=1,
        percent=True,
        filters=[
            dashfile.FilterMap("Grade Level", "grade_level", "v.grade_level", None)
        ],
        export_names={"region": "Region", "value": "Rate"},
    )


def _dashboard(sheets):
    return dashfile.Dashboard(
        key="lit",
        workbook="wb",
        views=["v"],
        owner_role="Teaching & Learning",
        asana_task="1",
        sheets=sheets,
    )


class FakeTableau:
    def __init__(self, end_session=False, filtered_rate="30.0%"):
        self.copies = []
        self.exports = []
        self.end_session = end_session
        self.filtered_rate = filtered_rate

    def publish_copy(self, workbook, sheets):
        self.copies.append((workbook, list(sheets)))
        return "copy-1"

    def export(self, copy, sheet, filters):
        if self.end_session:
            raise SessionEnded("Tableau ended the session again")
        self.exports.append((sheet, dict(filters)))
        rate = self.filtered_rate if filters else "22.5%"
        return [{"Region": "Camden", "Rate": rate}]


class FakeWarehouse:
    def run(self, sql):
        if "SELECT DISTINCT" in sql:
            return QueryResult([{"v": "3"}, {"v": "4"}], 0, 0.0)
        value = 0.3 if "grade_level" in sql and "IN (" in sql else 0.225
        return QueryResult([{"region": "Camden", "value": value}], 0, 0.0)


def test_one_copy_published_for_all_sheets():
    tbl = FakeTableau()
    setup_sheets.setup(
        _dashboard([_sheet("A"), _sheet("B")]), tbl, FakeWarehouse(), seed=1
    )
    assert tbl.copies == [("wb", ["A", "B"])]


def test_default_and_filtered_exports_match():
    tbl = FakeTableau()
    out = setup_sheets.setup(_dashboard([_sheet()]), tbl, FakeWarehouse(), seed=1)
    assert out[0].matched is True
    assert out[0].exports == 3
    assert {"Grade Level": "3"} in [f for _, f in tbl.exports]


def test_fixed_lod_style_mismatch_is_reported_on_that_filter_value():
    tbl = FakeTableau(filtered_rate="22.5%")
    out = setup_sheets.setup(_dashboard([_sheet()]), tbl, FakeWarehouse(), seed=1)
    assert out[0].matched is False
    assert any("Grade Level=3" in m for m in out[0].mismatches)
    assert not any(m.startswith("default") for m in out[0].mismatches)


def test_session_end_marks_sheet_not_set_up():
    out = setup_sheets.setup(
        _dashboard([_sheet()]), FakeTableau(end_session=True), FakeWarehouse(), seed=1
    )
    assert out[0].matched is False
    assert out[0].mismatches[0].startswith("not set up")


def test_export_values_parse_percent_and_commas():
    assert setup_sheets.parse_number("22.5%") == 22.5
    assert setup_sheets.parse_number("1,234") == 1234.0
    assert setup_sheets.parse_number("") is None


class BrokenWarehouse(FakeWarehouse):
    def run(self, sql):
        if "FROM t" in sql and "SELECT DISTINCT" not in sql and "region_b" in sql:
            raise RuntimeError("400 Unrecognized name: region_b")
        return super().run(sql)


def test_one_sheets_error_never_stops_the_others():
    broken = _sheet("B")
    broken.sql = broken.sql.replace("SELECT region", "SELECT region_b AS region")
    out = setup_sheets.setup(
        _dashboard([broken, _sheet("C")]), FakeTableau(), BrokenWarehouse(), seed=1
    )
    assert out[0].matched is False
    assert out[0].mismatches[0].startswith("not set up")
    assert out[1].matched is True


def test_parameters_go_with_every_export():
    sheet = _sheet("Growth (BOY to MOY)")
    sheet.parameters = {"Select Start Window Parameter": "BOY"}
    tbl = FakeTableau()
    setup_sheets.setup(_dashboard([sheet]), tbl, FakeWarehouse(), seed=1)
    assert all(f.get("Select Start Window Parameter") == "BOY" for _, f in tbl.exports)


def test_parameter_entries_export_their_shared_worksheet():
    a, b = _sheet("Growth (BOY to MOY)"), _sheet("Growth (MOY to EOY)")
    a.worksheet = b.worksheet = "Growth by School"
    tbl = FakeTableau()
    setup_sheets.setup(_dashboard([a, b]), tbl, FakeWarehouse(), seed=1)
    assert tbl.copies == [("wb", ["Growth by School"])]
    assert {sheet for sheet, _ in tbl.exports} == {"Growth by School"}


class RecordingWarehouse(FakeWarehouse):
    def __init__(self):
        self.sql = []

    def run(self, sql):
        self.sql.append(sql)
        return super().run(sql)


def test_setup_applies_the_sheets_default_filters():
    sheet = _sheet()
    sheet.filters.append(
        dashfile.FilterMap("Region", "region", "v.region_name", ["Camden"])
    )
    wh = RecordingWarehouse()
    setup_sheets.setup(_dashboard([sheet]), FakeTableau(), wh, extra=0, seed=1)
    compared = [s for s in wh.sql if "SELECT DISTINCT" not in s]
    assert all("CAST(region AS STRING) IN ('Camden')" in s for s in compared)


def test_export_aliases_map_display_names_back_to_values():
    sheet = _sheet()
    sheet.export_aliases = {"region": {"CAM": "Camden"}}
    rows = [{"Region": "CAM", "Rate": "22.5%"}]
    assert setup_sheets._from_export(sheet, rows) == {("Camden",): 22.5}


class RefusingTableau(FakeTableau):
    def publish_copy(self, workbook, sheets):
        raise RuntimeError("400011: Bad Request")


def test_a_failed_publish_marks_every_sheet_and_never_raises():
    out = setup_sheets.setup(
        _dashboard([_sheet("A"), _sheet("B")]),
        RefusingTableau(),
        FakeWarehouse(),
        seed=1,
    )
    assert [s.matched for s in out] == [False, False]
    assert all(s.mismatches[0].startswith("not set up: the TEMP-CB copy") for s in out)


def test_zero_keys_are_read_as_zero_not_blank():
    sheet = _sheet()
    assert setup_sheets._from_sql(sheet, [{"region": 0, "value": 0.5}]) == {
        ("0",): 50.0
    }
    assert setup_sheets._from_export(sheet, [{"Region": "0", "Rate": "50%"}]) == {
        ("0",): 50.0
    }


class BoolWarehouse(FakeWarehouse):
    def run(self, sql):
        if "SELECT DISTINCT" in sql:
            return QueryResult([{"v": False}, {"v": True}], 0, 0.0)
        return super().run(sql)


def test_true_false_values_are_written_the_way_bigquery_casts_them():
    tbl = FakeTableau()
    setup_sheets.setup(_dashboard([_sheet()]), tbl, BoolWarehouse(), seed=1)
    sent = [f.get("Grade Level") for _, f in tbl.exports if f]
    assert set(sent) <= {"true", "false"} and sent


def test_tableau_total_rows_are_skipped():
    rows = [{"Region": "Camden", "Rate": "50%"}, {"Region": "All", "Rate": "48%"}]
    assert setup_sheets._from_export(_sheet(), rows) == {("Camden",): 50.0}


def test_tableau_attribute_total_rows_are_skipped():
    rows = [{"Region": "Camden", "Rate": "50%"}, {"Region": "*", "Rate": "48%"}]
    assert setup_sheets._from_export(_sheet(), rows) == {("Camden",): 50.0}


def test_an_empty_default_export_is_not_a_match():
    class EmptyTableau(FakeTableau):
        def export(self, copy, sheet, filters):
            return []

    class EmptyWarehouse(FakeWarehouse):
        def run(self, sql):
            if "SELECT DISTINCT" in sql:
                return super().run(sql)
            return QueryResult([], 0, 0.0)

    out = setup_sheets.setup(
        _dashboard([_sheet()]), EmptyTableau(), EmptyWarehouse(), seed=1
    )
    assert out[0].matched is False
    assert "default: the export is empty, so nothing was compared" in out[0].mismatches


def test_export_rows_keeps_only_the_named_measure():
    sheet = _sheet()
    sheet.export_names["value"] = "Measure Values"
    sheet.export_rows = {"Measure Names": "School-Level"}
    rows = [
        {"Region": "Camden", "Measure Names": "School-Level", "Measure Values": "50%"},
        {"Region": "Camden", "Measure Names": "Region-Level", "Measure Values": "40%"},
    ]
    assert setup_sheets._from_export(sheet, rows) == {("Camden",): 50.0}


def test_an_exclusive_filter_is_never_exported_with_one_value():
    # Tableau reads a view filter on an "everything except" filter as the list
    # to leave out, so the export would show every other value instead.
    import random

    sheet = _sheet()
    sheet.filters = [
        dashfile.FilterMap(
            "Measure", "measure", "v.measure", ["Composite"], exclude=True
        )
    ]
    assert setup_sheets._candidates(sheet, FakeWarehouse(), random.Random(1), 3) == []


def test_export_count_counts_a_rosters_rows_per_key():
    sheet = _sheet()
    sheet.percent = False
    sheet.decimals = 0
    sheet.export_count = True
    rows = [
        {"Region": "Camden", "Student Number": "1"},
        {"Region": "Camden", "Student Number": "2"},
        {"Region": "Newark", "Student Number": "3"},
    ]
    assert setup_sheets._from_export(sheet, rows) == {
        ("Camden",): 2.0,
        ("Newark",): 1.0,
    }
