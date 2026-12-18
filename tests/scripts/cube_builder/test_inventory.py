# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_builder
from cube_builder import inventory, members, workbook_fields
from test_members import MetaCube, _cube, _dimension

_CATALOG = """# Gap catalog

## Other Dash (`other`)

### Measures

| metric | agg | source field / formula (trimmed) | dashboards | status | where | regions |
| ------ | --- | -------------------------------- | ---------- | ------ | ----- | ------- |
| Wrong Rate | Avg | `x` | d | cube-covered | `a.wrong` | all |

## DDI Suite (`ddi_suite`)

- workbook: DDI Suite

### Measures

| metric | agg | source field / formula (trimmed) | dashboards | status | where | regions |
| ------ | --- | -------------------------------- | ---------- | ------ | ----- | ------- |
| Mastery rate (`is_mastery_int`), overall/standard toggle | Avg | `x` | d | **cube-covered** | `student_assessment_scores.pct_proficient` / `is_mastery` | all |
| Walkthrough Rate | Avg | `y` | d | mart-ready | `fct_staff_observation_scores.score_value` | all |
| Unused Count | Sum | `z` | d | cube-covered | `a.unused` | all |

### Dimensions

| dimension | used as | status | where | regions |
| --------- | ------- | ------ | ----- | ------- |
| Student Tier (Bucket 1/2), Is SIPPS | rows | cube-covered | `student_tiers.tier` | all |

### Notes

| not | a | table |
"""


def _member(name, title=""):
    cube, short = name.split(".", 1)
    return members.Member(
        name=name,
        cube=cube,
        kind="measure",
        title=title,
        description="",
        sql="",
        sql_fingerprint="",
        fact="",
    )


def _use(caption, role="measure", name=None, presentation=False):
    return workbook_fields.FieldUse(
        caption=caption,
        name=name or caption,
        role=role,
        formula="",
        sheets=("S",),
        presentation=presentation,
    )


def _where_row(field, where, kind="measure"):
    return {"field": field, "kind": kind, "status": "cube-covered", "where": where}


def test_catalog_rows_reads_the_dashboards_measures_and_dimensions():
    rows = inventory.catalog_rows(_CATALOG, "ddi_suite")

    assert [(r["kind"], r["status"]) for r in rows] == [
        ("measure", "**cube-covered**"),
        ("measure", "mart-ready"),
        ("measure", "cube-covered"),
        ("dimension", "cube-covered"),
    ]
    assert (
        rows[0]["field"] == "Mastery rate (`is_mastery_int`), overall/standard toggle"
    )
    assert rows[3]["where"] == "`student_tiers.tier`"
    assert inventory.catalog_rows(_CATALOG, "nope") == []


def test_inventory_matches_members_and_flags_disagreements():
    catalog = inventory.catalog_rows(_CATALOG, "ddi_suite")
    review = [
        _use("Mastery Rate"),
        _use("Walkthrough Rate"),
        _use("SUM(Tardy Rate)", name="SUM(tardy_rate)"),
        _use("Student Tier", role="cut", name="nj_student_tier"),
    ]
    found = [
        _member("student_assessment_scores.pct_proficient"),
        _member("attendance.tardy_rate", title="Tardy Rate"),
    ]

    rows = {r.field: r for r in inventory.inventory(catalog, review, [], found)}

    mastery = rows["Mastery Rate"]
    assert mastery.member == "student_assessment_scores.pct_proficient"
    assert mastery.sources == ("catalog", "review")
    assert mastery.disagreement == ""
    walkthrough = rows["Walkthrough Rate"]
    assert walkthrough.member == ""
    assert walkthrough.disagreement == ""
    tardy = rows["SUM(Tardy Rate)"]
    assert tardy.member == "attendance.tardy_rate"
    assert tardy.sources == ("review",)
    assert tardy.disagreement == "not in catalog"
    assert rows["Student Tier"].kind == "dimension"
    assert rows["Student Tier"].sources == ("catalog", "review")
    only_catalog = rows["Unused Count"]
    assert only_catalog.sources == ("catalog",)
    assert only_catalog.disagreement == (
        "only in catalog; catalog says cube-covered, no member found"
    )


def test_inventory_flags_a_member_the_catalog_says_is_missing():
    catalog = [
        {
            "field": "Tardy Rate",
            "kind": "measure",
            "status": "mart-missing",
            "where": "",
        }
    ]
    found = [_member("attendance.tardy_rate", title="Tardy Rate")]

    (row,) = inventory.inventory(catalog, [_use("Tardy Rate")], [], found)

    assert row.member == "attendance.tardy_rate"
    assert row.disagreement == "catalog says mart-missing, member found"


def test_inventory_matches_a_member_by_the_fields_bare_name():
    found = [_member("attendance.nj_tier"), _member("other.nj_tier")]
    review = [_use("Tier", name="nj_tier"), _use("Rate", name="rate")]
    found.append(_member("attendance.rate"))

    rows = {r.field: r for r in inventory.inventory([], review, [], found)}

    assert rows["Rate"].member == "attendance.rate"
    assert rows["Tier"].member == "attendance.nj_tier"
    assert "several" not in rows["Tier"].disagreement


def test_inventory_leaves_out_presentation_fields():
    catalog = [
        {"field": "Viewer Url", "kind": "dimension", "status": "x", "where": ""},
    ]
    review = [
        _use("Viewer Url", role="cut", presentation=True),
        _use("Tardy Rate"),
    ]
    asana = [{"field": "viewer url", "status": "open"}]

    rows = inventory.inventory(catalog, review, asana, [])

    assert [r.field for r in rows] == ["Tardy Rate"]


def test_inventory_lists_deferred_asana_items_without_planning_them():
    asana = [
        {"field": "Tardy Rate", "status": "open"},
        {"field": "Parent Contact Rate", "status": "deferred"},
        {"field": "Brand New", "status": "open"},
    ]

    rows = {
        r.field: r for r in inventory.inventory([], [_use("Tardy Rate")], asana, [])
    }

    assert rows["Tardy Rate"].sources == ("review", "asana")
    assert rows["Tardy Rate"].disagreement == "not in catalog"
    assert rows["Parent Contact Rate"].sources == ("asana",)
    assert (
        rows["Parent Contact Rate"].disagreement == "only in asana; deferred in asana"
    )
    assert rows["Brand New"].disagreement == "only in asana"


def test_inventory_attaches_an_asana_item_to_the_catalog_row_it_names():
    catalog = [
        {
            "field": "Unused Count",
            "kind": "measure",
            "status": "mart-ready",
            "where": "",
        }
    ]
    asana = [{"field": "unused count", "status": "open"}]

    (row,) = inventory.inventory(catalog, [], asana, [])

    assert row.sources == ("catalog", "asana")
    assert row.disagreement == ""


def test_inventory_gives_a_dimension_its_backticked_where_member():
    catalog = inventory.catalog_rows(_CATALOG, "ddi_suite")
    found = [_dimension("student_tiers.tier", title="Tier")]

    rows = {
        r.field: r
        for r in inventory.inventory(
            catalog, [_use("Student Tier", role="cut", name="nj_tier")], [], found
        )
    }

    assert rows["Student Tier"].member == "student_tiers.tier"
    assert rows["Student Tier"].disagreement == ""


def test_inventory_flags_a_cube_covered_dimension_with_no_member():
    catalog = inventory.catalog_rows(_CATALOG, "ddi_suite")

    rows = {
        r.field: r
        for r in inventory.inventory(
            catalog, [_use("Student Tier", role="cut", name="nj_tier")], [], []
        )
    }

    assert rows["Student Tier"].disagreement == (
        "catalog says cube-covered, no member found"
    )


def test_inventory_does_not_join_on_a_later_fragment_of_a_catalog_cell():
    catalog = inventory.catalog_rows(_CATALOG, "ddi_suite")
    review = [_use("Mastery Rate"), _use("Overall Score")]

    rows = {r.field: r for r in inventory.inventory(catalog, review, [], [])}

    assert rows["Mastery Rate"].sources == ("catalog", "review")
    assert rows["Overall Score"].sources == ("review",)


def test_inventory_notes_a_catalog_row_joining_several_fields():
    catalog = [
        {
            "field": "Student Tier (Bucket 1/2/Unbucketed), Is Low 25 FL, Is SIPPS",
            "kind": "dimension",
            "status": "mart-ready",
            "where": "",
        }
    ]
    review = [
        _use("Student Tier", role="cut"),
        _use("Is SIPPS", role="cut"),
        _use("Bucket", role="cut"),
    ]

    rows = {r.field: r for r in inventory.inventory(catalog, review, [], [])}

    for caption in ("Student Tier", "Is SIPPS"):
        assert rows[caption].sources == ("catalog", "review")
        assert "catalog row matches several fields" in rows[caption].disagreement
    assert rows["Bucket"].sources == ("review",)


def test_inventory_resolves_a_cube_level_where_name_to_a_view_member():
    found = [_member("student_assessment_scores_view.pct_proficient")]
    catalog = [
        _where_row("Pct Proficient", "`student_assessment_scores.pct_proficient`")
    ]

    (row,) = inventory.inventory(catalog, [_use("Pct Proficient")], [], found)

    assert row.member == "student_assessment_scores_view.pct_proficient"
    assert row.disagreement == ""


def test_inventory_resolves_a_dashboard_measure_to_the_measure_not_a_dimension():
    cube = MetaCube(
        [
            _cube(
                "v",
                ["pct_proficient"],
                kind="view",
                dimensions=[{"name": "v.is_mastery", "title": "Is Mastery Int"}],
            )
        ],
        {"v.pct_proficient": ("fct_a", "avg(`t`.x)")},
    )
    found = members.members(cube)
    use = _use("AVG(Is Mastery Int)", name="AVG(Is Mastery Int)")
    catalog = [_where_row("Is Mastery Int", "`v.pct_proficient`")]

    (row,) = inventory.inventory(catalog, [use], [], found)

    assert row.member == "v.pct_proficient"


def test_inventory_ignores_a_where_ref_to_a_dimension_for_a_measure_row():
    found = [
        _dimension("v.is_mastery", title="Is Mastery Int"),
        _member("v.pct_proficient"),
    ]
    catalog = [_where_row("Is Mastery Int", "`student_scores.is_mastery`")]

    (row,) = inventory.inventory(catalog, [_use("AVG(Is Mastery Int)")], [], found)

    assert row.member == ""
    assert "catalog names dimension is_mastery; no matching measure" in (
        row.disagreement
    )


def test_inventory_takes_the_measure_when_where_names_a_dimension_and_a_measure():
    found = [_dimension("v.is_mastery"), _member("v.pct_proficient")]
    catalog = [
        _where_row("Is Mastery Int", "`student_scores.is_mastery`, `v.pct_proficient`")
    ]

    (row,) = inventory.inventory(catalog, [_use("AVG(Is Mastery Int)")], [], found)

    assert row.member == "v.pct_proficient"


def test_inventory_ignores_a_where_ref_to_a_measure_for_a_dimension_row():
    found = [_member("v.pct_proficient")]
    catalog = [_where_row("Score", "`v.pct_proficient`", kind="dimension")]

    (row,) = inventory.inventory(catalog, [_use("Score", role="cut")], [], found)

    assert row.member == ""
    assert "catalog names measure pct_proficient; no matching dimension" in (
        row.disagreement
    )


def test_inventory_resolves_a_where_name_to_a_cube_prefixed_view_member():
    found = [
        _dimension("other_view.region_name"),
        _dimension("v.locations_location_name"),
    ]
    catalog = [_where_row("School", "`locations.location_name`", kind="dimension")]

    (row,) = inventory.inventory(catalog, [_use("School", role="cut")], [], found)

    assert row.member == "v.locations_location_name"
    assert row.disagreement == ""


def test_inventory_counts_one_short_name_on_several_views_as_one_member():
    found = [_dimension(f"{v}.grade_level") for v in ("a_view", "b_view", "c_view")]

    (row,) = inventory.inventory(
        [], [_use("Grade", role="cut", name="grade_level")], [], found
    )

    assert row.member == "a_view.grade_level"
    assert row.disagreement == "not in catalog"


def test_inventory_notes_different_short_names_matching_one_title():
    found = [
        _dimension("v.school_name", title="School"),
        _dimension("v.location_name", title="School"),
    ]

    (row,) = inventory.inventory([], [_use("School", role="cut", name="x")], [], found)

    assert row.member == ""
    assert "several cubes" in row.disagreement


def test_catalog_rows_for_a_slug_with_no_section_is_empty():
    assert (
        inventory.catalog_rows("## other_dashboard\n| a | b |\n", "lit_dashboard") == []
    )
