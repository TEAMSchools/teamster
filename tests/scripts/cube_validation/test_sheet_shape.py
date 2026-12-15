import dataclasses
from datetime import datetime, timezone
from pathlib import Path

import pytest

# trunk-ignore(pyright/reportAttributeAccessIssue): conftest.py registers cube_validation
from cube_validation import compare, pipeline, rebuild, results

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation.config import ColumnPair, Comparison, RowSpec

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation.find_field import sheet_shape

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation.timetravel import pin_clock

DS = "[federated.x]"

TWB = f"""<?xml version='1.0' encoding='utf-8' ?>
<workbook xmlns:user='http://www.tableausoftware.com/xml/user'>
  <worksheets>
    <worksheet name='Roster'>
      <table>
        <view>
          <datasource-dependencies datasource='federated.x'>
            <column caption='Region' name='[region]' role='dimension' />
            <column caption='Team' name='[team]' role='dimension' />
            <column caption='Last First' name='[lastfirst]' role='dimension' />
            <column caption='Academic Year' name='[academic_year]' role='dimension' />
            <column caption='Enroll Status' name='[enroll_status]' role='dimension' />
            <column caption='Term' name='[term]' role='dimension' />
            <column caption='Calendar Date' name='[calendardate]' role='dimension' />
            <column caption='School ID' name='[schoolid]' role='dimension' />
            <column caption='My Schools' name='[Calculation_9]' role='dimension'>
              <calculation class='tableau' formula='ISMEMBEROF("x") OR USERNAME() = [email]' />
            </column>
            <column caption='# Tardy' name='[Calculation_1]' role='measure'>
              <calculation class='tableau' formula='SUM([is_tardy])' />
            </column>
          </datasource-dependencies>
          <filter class='categorical' column='{DS}.[:Measure Names]'>
            <groupfilter function='member' level='[:Measure Names]' member='x' />
          </filter>
          <filter class='categorical' column='{DS}.[Regional user filter]' context='true' />
          <filter class='categorical' column='{DS}.[none:Calculation_9:nk]'>
            <groupfilter function='member' level='[none:Calculation_9:nk]' member='true' />
          </filter>
          <filter class='categorical' column='{DS}.[none:academic_year:ok]'>
            <groupfilter function='level-members' level='[none:academic_year:ok]' user:ui-enumeration='all' />
          </filter>
          <filter class='categorical' column='{DS}.[none:enroll_status:ok]'>
            <groupfilter function='member' level='[none:enroll_status:ok]' member='0' user:ui-enumeration='inclusive' />
          </filter>
          <filter class='categorical' column='{DS}.[none:term:nk]'>
            <groupfilter function='level-members' level='[none:term:nk]' user:ui-enumeration='all' />
          </filter>
          <filter class='quantitative' column='{DS}.[none:calendardate:qk]' />
          <filter class='categorical' column='{DS}.[none:team:nk]'>
            <groupfilter function='level-members' level='[none:team:nk]' user:ui-enumeration='all' />
          </filter>
        </view>
        <panes>
          <pane>
            <encodings>
              <lod column='{DS}.[attr:schoolid:qk]' />
              <lod column='{DS}.[:Measure Names]' />
            </encodings>
          </pane>
        </panes>
        <rows>({DS}.[none:lastfirst:nk] / ({DS}.[none:region:nk] / {DS}.[none:team:nk]))</rows>
        <cols>{DS}.[:Measure Names]</cols>
      </table>
    </worksheet>
  </worksheets>
</workbook>
"""


def _comparison(**kw):
    return Comparison(
        id="c",
        measure="count_tardy_days",
        sheet="Roster",
        dims=[ColumnPair(dashboard="region", cube="regions_region_name")],
        filters={
            "Academic Year": ColumnPair(
                dashboard="academic_year", cube="dates_academic_year"
            )
        },
        rows=RowSpec(
            grain=[ColumnPair(dashboard="calendardate", cube="attendance_date")],
            values=[],
        ),
        **kw,
    )


def test_sheet_gaps_name_unmapped_cuts_and_filters():
    gaps = rebuild.sheet_gaps(TWB, _comparison())

    # Region is a mapped dim; ATTR(School ID) is an aggregate, not a cut.
    assert gaps.cuts == ["Last First", "Team"]
    # Team is reported once, as a cut. Academic Year and Calendar Date map to
    # Cube members. Measure Names, the user filter and the ISMEMBEROF field are
    # permissions or layout, not cuts.
    assert gaps.filters == ["Enroll Status", "Term"]
    assert gaps.restricting == ["Enroll Status"]


def test_sheet_gaps_never_copy_filter_values():
    gaps = rebuild.sheet_gaps(TWB, _comparison())
    shown = " ".join(gaps.cuts + gaps.filters + gaps.restricting)
    assert "0" not in shown and "true" not in shown


LONG = [
    {"Region": "Newark", "Team": "A", "Measure Names": "# Tardy", "Measure Values": "3"},
    {"Region": "Newark", "Team": "A", "Measure Names": "# Present", "Measure Values": "90"},
    {"Region": "Newark", "Team": "B", "Measure Names": "# Tardy", "Measure Values": "2"},
    {"Region": "Camden", "Team": "C", "Measure Names": "# Tardy", "Measure Values": ""},
]  # fmt: skip


def test_long_export_keeps_the_named_field():
    rows = rebuild.long_to_wide(LONG, "# Tardy")
    assert rows == [
        {"Region": "Newark", "Team": "A", "# Tardy": "3"},
        {"Region": "Newark", "Team": "B", "# Tardy": "2"},
        {"Region": "Camden", "Team": "C", "# Tardy": ""},
    ]


def test_long_export_without_a_matching_field_lists_the_names():
    with pytest.raises(pipeline.Refusal, match=r"'# Tardies'.*# Present, # Tardy"):
        rebuild.long_to_wide(LONG, "# Tardies")


def test_long_export_needs_sheet_field():
    with pytest.raises(pipeline.Refusal, match=r"sheet_field.*# Present, # Tardy"):
        rebuild.long_to_wide(LONG, None)


def test_wide_export_passes_through():
    wide = [{"Region": "Newark", "Rate": "0.9"}]
    assert rebuild.long_to_wide(wide, "Rate") is wide


def test_sheet_field_names_the_wide_value_column():
    comparison = _comparison(sheet_field="Rate")
    mapping, value = rebuild._export_columns(
        comparison, ["Region", "Rate", "Count"], []
    )
    assert mapping == {"Region": "region"} and value == "Rate"


def test_sheet_field_missing_from_a_wide_export_refuses():
    with pytest.raises(pipeline.Refusal, match=r"sheet_field 'Ratio'.*Rate, Count"):
        rebuild._export_columns(
            _comparison(sheet_field="Ratio"), ["Region", "Rate", "Count"], []
        )


def _cells(split_rows):
    rows = rebuild.long_to_wide(LONG, "# Tardy")
    return rebuild._export_cells(
        _comparison(sheet_field="# Tardy", split_rows=split_rows),
        rows,
        {"Region": "region"},
        "# Tardy",
        [],
        [],
        shelf_dims=set(),
        ignored=set(),
    )


def test_split_rows_sum_adds_rows_sharing_the_mapped_dims():
    cells, totals, summed = _cells("sum")
    assert cells == [
        {"region": "Newark", "value": "5"},
        {"region": "Camden", "value": ""},
    ]
    assert totals == 0 and summed == 1


def test_split_rows_default_leaves_rows_for_the_rebuild_check_to_refuse():
    cells, _, summed = _cells("refuse")
    assert [c["region"] for c in cells] == ["Newark", "Newark", "Camden"]
    assert summed == 0


@pytest.mark.parametrize(
    "entry, sql",
    [
        ({"dashboard": "enroll_status", "operator": "equals", "values": [0]}, "enroll_status IN (0)"),
        ({"dashboard": "att_code", "operator": "not_equals", "values": ["TD"]}, "(att_code IS NULL OR NOT CAST(att_code AS STRING) IN ('TD'))"),
        ({"dashboard": "membershipvalue", "operator": "gt", "values": [0]}, "membershipvalue > 0"),
        ({"dashboard": "attendancevalue", "operator": "set"}, "attendancevalue IS NOT NULL"),
    ],
)  # fmt: skip
def test_dashboard_filters_join_every_cut_predicate(entry, sql):
    comparison = _comparison(dashboard_filters=[entry])
    assert pipeline.dashboard_predicate(comparison, {}).endswith(sql)
    # They narrow the dashboard side only, so Cube's filters never see them.
    assert pipeline._cut_cube_filters("v", comparison, {}) == []


def test_dashboard_filter_relative_to_the_week_end_pins_to_the_run():
    today = "CURRENT_DATE('America/New_York')"
    week_end = f"8 - EXTRACT(DAYOFWEEK FROM {today})"
    entries = [
        {"dashboard": "administered_at", "operator": "lte", "days_from_week_end": 0},
        {"dashboard": "administered_at", "operator": "gt", "days_from_week_end": -7},
    ]
    sql = pipeline.dashboard_predicate(_comparison(dashboard_filters=entries), {})

    assert sql.endswith(
        f"administered_at <= DATE_ADD({today}, INTERVAL {week_end} DAY) AND "
        f"administered_at > DATE_ADD({today}, INTERVAL {week_end} - 7 DAY)"
    )
    pinned = pin_clock(sql, datetime(2026, 10, 29, 15, tzinfo=timezone.utc))
    assert "CURRENT_DATE" not in pinned.upper()
    assert (
        pinned.count(
            "date(timestamp '2026-10-29 15:00:00.000000+00:00', 'America/New_York')"
        )
        == 4
    )


def test_sheet_gaps_keep_a_dashboard_only_filter_as_missing():
    entry = {"dashboard": "enroll_status", "operator": "equals", "values": [0]}
    gaps = rebuild.sheet_gaps(TWB, _comparison(dashboard_filters=[entry]))
    assert "Enroll Status" in gaps.filters


SIDE = [
    {"Region": "Newark", "Team": "A", "Membershipvalue": "5", "Measure Names": "# Tardy", "Measure Values": "3"},
    {"Region": "Newark", "Team": "A", "Membershipvalue": "5", "Measure Names": "# Present", "Measure Values": "90"},
    {"Region": "Newark", "Team": "B", "Membershipvalue": "4", "Measure Names": "# Tardy", "Measure Values": "2"},
    {"Region": "Newark", "Team": "B", "Membershipvalue": "4", "Measure Names": "# Present", "Measure Values": "80"},
]  # fmt: skip


def test_long_export_reads_a_column_beside_measure_names_once_per_mark():
    # The column repeats on every Measure Names row of a mark; keeping them all
    # would count it once per field.
    assert rebuild.long_to_wide(SIDE, "Membershipvalue") == [
        {"Region": "Newark", "Team": "A", "Membershipvalue": "5"},
        {"Region": "Newark", "Team": "B", "Membershipvalue": "4"},
    ]


def test_a_column_beside_measure_names_sums_split_rows_once():
    rows = rebuild.long_to_wide(SIDE, "Membershipvalue")
    cells, _, summed = rebuild._export_cells(
        _comparison(sheet_field="Membershipvalue", split_rows="sum"),
        rows,
        {"Region": "region"},
        "Membershipvalue",
        [],
        [],
        shelf_dims=set(),
        ignored=set(),
    )
    assert cells == [{"region": "Newark", "value": "9"}] and summed == 1


def test_unknown_sheet_field_lists_names_and_columns():
    with pytest.raises(pipeline.Refusal, match=r"# Present, # Tardy.*Membershipvalue"):
        rebuild.long_to_wide(SIDE, "Nope")


ENROLLED = {"dashboard": "enroll_status", "operator": "equals", "values": [0]}


def _filtered():
    return Comparison(
        id="c",
        measure="count_tardy_days",
        sheet="Roster",
        dashboard_view="kipptaf_tableau.rpt_d",
        sheet_query="sum(is_tardy)",
        dashboard_filters=[ENROLLED],
        dims=[
            ColumnPair(dashboard="student_number", cube="lea_student_identifier"),
            ColumnPair(dashboard="region", cube="regions_region_name"),
        ],
        rows=RowSpec(
            grain=[
                ColumnPair(dashboard="student_number", cube="lea_student_identifier")
            ],
            values=[],
        ),
    )


def test_dashboard_rows_keep_filtered_rows_with_a_flag():
    sql = pipeline.dashboard_rows_sql(_cfg(), _filtered())
    assert "COALESCE(enroll_status IN (0), FALSE) AS __df0" in sql
    assert "WHERE" in sql and "enroll_status IN (0)" not in sql.split("WHERE", 1)[1]


def test_dashboard_rows_take_the_rows_scope_and_the_probe_does_not():
    from dataclasses import replace

    base = _filtered()
    scoped = replace(
        base,
        rows=replace(
            base.rows,
            dashboard_scope=[
                {"dashboard": "iep_status", "operator": "equals", "values": ["No IEP"]}
            ],
        ),
    )

    where = pipeline.dashboard_rows_sql(_cfg(), scoped).split("WHERE", 1)[1]

    assert "(CAST(iep_status AS STRING) IN ('No IEP'))" in where
    assert "iep_status" not in pipeline.sheet_query(_cfg(), scoped, {})


def test_unfiltered_probe_drops_only_the_dashboard_filters():
    comparison = _filtered()
    assert "enroll_status IN (0)" in pipeline.sheet_query(_cfg(), comparison, {})
    unfiltered = pipeline.sheet_query(_cfg(), comparison, {}, with_filters=False)
    assert "enroll_status" not in unfiltered


def test_row_groups_never_split_by_a_grain_dim():
    assert pipeline.group_dims(_filtered()) == [
        ColumnPair(dashboard="region", cube="regions_region_name")
    ]


def test_cells_the_dashboard_filter_drops_are_explained():
    comparison = _comparison(dashboard_filters=[ENROLLED])
    cube = [
        {"regions_region_name": "Newark", "value": 5},
        {"regions_region_name": "Camden", "value": 2},
    ]
    dash = [{"region": "Camden", "value": 2}]
    unfiltered = [{"region": "Newark", "value": 5}, {"region": "Camden", "value": 2}]
    cells = compare._cells(comparison, {}, dash, cube, 0, unfiltered)
    assert sorted(c.verdict for c in cells) == ["dashboard_filtered", "pass"]
    # Without the unfiltered probe the same cell reads as Cube-only.
    assert "cube_only" in {
        c.verdict for c in compare._cells(comparison, {}, dash, cube, 0)
    }


def _cfg():
    # trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
    from cube_validation.config import ViewConfig

    return ViewConfig(view="v", fact="kipptaf_marts.fct_f", comparisons=[])


def _cell(cut, key, dims, dashboard, cube, verdict):
    return pipeline.Cell("c", cut, key, dashboard, cube, verdict, dims)


def test_candidate_causes_name_patterns_clusters_and_definitions():
    comparison = Comparison(
        id="c",
        measure="count_tardy_days",
        sheet_query="sum(is_tardy)",
        dims=[
            ColumnPair(dashboard="student_number", cube="lea_student_identifier"),
            ColumnPair(dashboard="grade_level", cube="grade_level"),
        ],
        rows=RowSpec(
            grain=[
                ColumnPair(dashboard="student_number", cube="lea_student_identifier")
            ],
            values=[],
        ),
        definitions={"dashboard": "codes ET, T", "cube": "codes T%"},
    )
    miami = '{"Region": "Miami"}'
    cells = [
        _cell(miami, f"s{i}", (("lea_student_identifier", f"s{i}"), ("grade_level", "9")), 0.0, None, "dashboard_only")
        for i in range(3)
    ] + [
        _cell("{}", "s9", (("lea_student_identifier", "s9"), ("grade_level", "5")), 4.0, 5.0, "differs"),
    ]  # fmt: skip
    causes = results.candidate_causes(comparison, cells, 0, "sum(`t`.is_tardy)")
    assert "3 cells: Cube is blank where the dashboard shows 0" in causes
    assert "1 cell: 1 display unit apart at 0 decimals" in causes
    assert f"3 of 4 in cut {miami}" in causes
    assert "3 of 4 have grade_level = 9" in causes
    assert (
        "Cube computes `count_tardy_days` as sum(`t`.is_tardy); the sheet query "
        "is sum(is_tardy)" in causes
    )
    assert "Recorded definitions: dashboard codes ET, T; Cube codes T%" in causes
    # A grain dim never shows: its values are students.
    assert not any("lea_student_identifier" in c or "s9" in c for c in causes)


def test_sheet_gaps_skip_a_table_calculation():
    twb = TWB.replace(
        "{DS}.[none:team:nk]))</rows>".replace("{DS}", DS),
        "{DS}.[none:team:nk] / {DS}.[rank:sum:x:qk]))</rows>".replace("{DS}", DS),
    )
    assert rebuild.sheet_gaps(twb, _comparison()).cuts == ["Last First", "Team"]


NOTES_TWB = f"""<?xml version='1.0' encoding='utf-8' ?>
<workbook xmlns:user='http://www.tableausoftware.com/xml/user'>
  <datasources>
    <datasource name='Parameters'>
      <column caption='Metric' name='[Parameter 1]' role='measure' />
    </datasource>
    <datasource name='federated.x'>
      <column caption='Grade Copy' name='[Calculation_2]'>
        <calculation class='tableau' formula='[grade_level]' />
      </column>
      <column caption='Show Rate' name='[Calculation_3]'>
        <calculation class='tableau' formula='[Parameters].[Parameter 1] = "ADA"' />
      </column>
    </datasource>
  </datasources>
  <worksheets>
    <worksheet name='Roster'>
      <table>
        <view>
          <datasource-dependencies datasource='federated.x'>
            <column caption='Grade' name='[grade_level]' role='dimension' />
            <column caption='Enroll Status' name='[enroll_status]' role='dimension' />
            <column caption='Grade Copy' name='[Calculation_2]' role='dimension'>
              <calculation class='tableau' formula='[grade_level]' />
            </column>
            <column caption='Show Rate' name='[Calculation_3]' role='dimension'>
              <calculation class='tableau' formula='[Parameters].[Parameter 1] = "ADA"' />
            </column>
          </datasource-dependencies>
          <filter class='categorical' column='{DS}.[none:Calculation_2:nk]'>
            <groupfilter function='level-members' level='[none:Calculation_2:nk]' />
          </filter>
          <filter class='categorical' column='{DS}.[none:Calculation_3:nk]'>
            <groupfilter function='level-members' level='[none:Calculation_3:nk]' />
          </filter>
          <filter class='categorical' column='{DS}.[none:enroll_status:nk]'>
            <groupfilter function='level-members' level='[none:enroll_status:nk]' />
          </filter>
        </view>
        <rows>{DS}.[none:grade_level:nk]</rows>
      </table>
    </worksheet>
  </worksheets>
</workbook>
"""


def test_sheet_gaps_notes_copies_and_display_switches():
    base = _comparison()
    comparison = dataclasses.replace(
        base,
        filters={
            **base.filters,
            "Grade": ColumnPair(dashboard="grade_level", cube="grade"),
        },
    )
    gaps = rebuild.sheet_gaps(NOTES_TWB, comparison)
    assert gaps.filters == ["Enroll Status", "Grade Copy", "Show Rate"]
    assert gaps.notes == {
        "Grade Copy": "copy of Grade",
        "Show Rate": "display switch on Metric",
    }
    assert gaps.columns == {"Enroll Status": "enroll_status"}


def test_an_apostrophe_in_a_comment_cannot_hide_a_field():
    formula = "[Parameters].[A] = \"x\" // it's\nAND [grade]>1 // don't"

    assert rebuild._parameter_only(formula) is None


def test_sheet_gaps_note_nothing_when_a_parameter_mixes_with_a_field():
    twb = NOTES_TWB.replace(
        "formula='[Parameters].[Parameter 1] = \"ADA\"'",
        "formula='IF [grade_level] &gt;= [Parameters].[Parameter 1] THEN 1 END'",
    )
    gaps = rebuild.sheet_gaps(twb, _comparison())
    assert "Show Rate" in gaps.filters
    assert "Show Rate" not in gaps.notes


def test_sheet_gaps_copy_note_uses_the_sheet_caption_for_a_dim():
    base = _comparison()
    comparison = dataclasses.replace(
        base,
        dims=[*base.dims, ColumnPair(dashboard="grade_level", cube="grade")],
    )
    gaps = rebuild.sheet_gaps(NOTES_TWB, comparison)
    assert gaps.notes["Grade Copy"] == "copy of Grade"


DKI_TWB = (Path(__file__).parent / "fixtures" / "dki_grid.twb").read_text()


def test_sheet_shape_and_gaps_list_a_filter_on_a_code_group():
    # Discipline is a categorical bin over subject_area; its filter column has
    # no derivation prefix.
    shape = sheet_shape(DKI_TWB, "Mastery Grid")
    assert (
        "Discipline: chosen values hidden (narrows the sheet); decide whether "
        "the sheet query needs it"
    ) in shape.filters
    assert not any("ELA" in f for f in shape.filters)

    gaps = rebuild.sheet_gaps(
        DKI_TWB, dataclasses.replace(_comparison(), sheet="Mastery Grid")
    )
    assert "Discipline" in gaps.filters and "Discipline" in gaps.restricting
    # A group is no datasource column, so the sort gets none to value-check.
    assert "Discipline" not in gaps.columns


def test_sheet_shape_lists_an_all_members_group_filter_as_all():
    twb = DKI_TWB.replace(
        "<groupfilter function='member' level='[Discipline]' member='&quot;ELA&quot;'",
        "<groupfilter function='level-members' level='[Discipline]'",
    )
    assert "Discipline: All" in sheet_shape(twb, "Mastery Grid").filters


# A percent-of-total over a distinct count of a dimension: the format rule sits
# on the count's column instance, and the counted column is not a measure.
COUNTD_TWB = f"""<?xml version='1.0' encoding='utf-8' ?>
<workbook>
  <worksheets>
    <worksheet name='Growth'>
      <table>
        <view>
          <datasource-dependencies datasource='federated.x'>
            <column caption='School' name='[school]' role='dimension' />
            <column caption='Student Number' name='[student_number]' role='dimension' />
            <column-instance column='[student_number]' derivation='CountD' name='[ctd:student_number:qk]' pivot='key' type='quantitative' />
            <column-instance column='[school]' derivation='None' name='[none:school:nk]' pivot='key' type='nominal' />
          </datasource-dependencies>
        </view>
        <style>
          <style-rule element='cell'>
            <format attr='text-format' field='{DS}.[pcto:ctd:student_number:qk:1]' value='p0%' />
          </style-rule>
        </style>
      </table>
    </worksheet>
  </worksheets>
</workbook>
"""


def test_format_targets_include_a_counted_dimension():
    targets = rebuild._format_targets(COUNTD_TWB, "Growth")
    assert targets == ["[student_number]"]
    # trunk-ignore(pyright/reportAttributeAccessIssue): conftest.py registers cube_validation
    from cube_validation import tableau

    assert "p0%" not in tableau.drop_number_formats(COUNTD_TWB, targets)


def test_format_targets_keep_measures_first():
    assert rebuild._format_targets(TWB, "Roster") == ["[Calculation_1]"]


def test_format_targets_skip_a_continuous_date():
    twb = COUNTD_TWB.replace(
        "<column-instance column='[school]'",
        "<column caption='Week' name='[week_start]' role='dimension' />\n"
        "            <column-instance column='[week_start]' derivation='Week-Trunc' "
        "name='[twk:week_start:qk]' pivot='key' type='quantitative' />\n"
        "            <column-instance column='[school]'",
    )
    assert rebuild._format_targets(twb, "Growth") == ["[student_number]"]


def test_format_targets_list_measures_before_a_counted_dimension():
    twb = COUNTD_TWB.replace(
        "<column-instance column='[student_number]'",
        "<column caption='Rate' name='[Calculation_7]' role='measure' />\n"
        "            <column-instance column='[student_number]'",
    )
    assert rebuild._format_targets(twb, "Growth") == [
        "[Calculation_7]",
        "[student_number]",
    ]
