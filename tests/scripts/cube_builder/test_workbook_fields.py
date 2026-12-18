from pathlib import Path

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_builder
from cube_builder import workbook_fields


def _twb(sheets: str = "", columns: str = "", extra_sheet_cols: str = "") -> str:
    return f"""<?xml version='1.0' encoding='utf-8' ?>
<workbook>
  <datasources>
    <datasource name='ds'>
      <column datatype='string' name='[tardy_code]' role='dimension'>
        <calculation class='categorical-bin' column='[code]'>
          <bin value='&quot;Tardy&quot;'><value>&quot;T&quot;</value>
            <value>&quot;ET&quot;</value></bin>
        </calculation>
      </column>
      {columns}
    </datasource>
  </datasources>
  <worksheets>{sheets}</worksheets>
</workbook>"""


def _sheet(name: str, deps: str, rows: str = "", cols: str = "", body: str = "") -> str:
    return f"""<worksheet name='{name}'><table><view>
      <datasource-dependencies datasource='ds'>{deps}</datasource-dependencies>
      {body}</view>
      <rows>{rows}</rows><cols>{cols}</cols></table></worksheet>"""


_CALC_COLUMNS = """
  <column caption='Tardy Rate' name='[Calc_1]' role='measure'>
    <calculation class='tableau' formula='SUM(IIF([tardy_code] = 1, 1, 0))' />
  </column>
  <column caption='Open Link' name='[Calc_2]' role='dimension'>
    <calculation class='tableau' formula='"https://x.test/" + [school]' />
  </column>
  <column caption='Mine' name='[Calc_3]' role='dimension'>
    <calculation class='tableau' formula='[owner] = USERNAME()' />
  </column>
  <column caption='Tardy Group' name='[Calc_4]' role='dimension'>
    <calculation class='tableau' formula='IF [tardy_code] = "T" THEN 1 END' />
  </column>
  <column caption='Cap' name='[Parameter 1]' param-domain-type='any' role='measure'>
    <calculation class='tableau' formula='5' />
  </column>
"""


def _dep(name: str, deriv: str, abbr: str, role: str = "dimension", cap: str = ""):
    caption = f" caption='{cap}'" if cap else ""
    return (
        f"<column{caption} name='[{name}]' role='{role}' />"
        f"<column-instance column='[{name}]' derivation='{deriv}' "
        f"name='[{abbr}:{name}:nk]' pivot='key' type='nominal' />"
    )


def _workbook() -> str:
    one = _sheet(
        "One",
        _dep("Calc_1", "User", "usr", "measure", "Tardy Rate")
        + _dep("school", "None", "none")
        + _dep("Calc_2", "User", "usr", cap="Open Link")
        + _dep("Parameter 1", "None", "none", "measure", "Cap")
        + "<column name='[Parameter 1]' param-domain-type='any' role='measure' />",
        rows="([ds].[none:school:nk] * [ds].[usr:Calc_2:nk])",
        cols="[ds].[usr:Calc_1:nk]",
        body="<filter class='categorical' column='[ds].[none:region:nk]'>"
        "<groupfilter function='member' level='[none:region:nk]' member='&quot;A&quot;' />"
        "</filter>",
    )
    two = _sheet(
        "Two",
        _dep("Calc_1", "User", "usr", "measure", "Tardy Rate")
        + _dep("Calc_3", "User", "usr", cap="Mine")
        + _dep("Calc_4", "User", "usr", cap="Tardy Group")
        + _dep("school", "None", "none")
        + _dep("membership", "Sum", "sum", "measure"),
        rows="[ds].[usr:Calc_4:nk]",
        cols="[ds].[usr:Calc_1:nk] [ds].[sum:membership:qk]",
        body="<filter class='categorical' column='[ds].[none:school:nk]'>"
        "<groupfilter function='level-members' level='[none:school:nk]' />"
        "</filter>"
        "<filter class='categorical' column='[ds].[usr:Calc_3:nk]'>"
        "<groupfilter function='member' level='[usr:Calc_3:nk]' member='true' />"
        "</filter>",
    )
    return _twb(one + two, _CALC_COLUMNS)


def _by_name(uses) -> dict:
    return {u.caption: u for u in uses}


def _measure_names_filter(*members: str, function: str = "union") -> str:
    groups = "".join(
        "<groupfilter function='member' level='[:Measure Names]' "
        f"member='&quot;[ds].[{m}]&quot;' />"
        for m in members
    )
    return (
        "<filter class='categorical' column='[ds].[:Measure Names]'>"
        f"<groupfilter function='{function}'>{groups}</groupfilter>"
        "</filter>"
    )


def test_inventory_lists_each_field_once_with_all_its_sheets():
    uses = workbook_fields.workbook_inventory(_workbook())

    assert len({u.caption for u in uses}) == len(uses)
    by = _by_name(uses)
    assert by["Tardy Rate"].role == "measure"
    assert by["Tardy Rate"].sheets == ("One", "Two")
    assert by["school"].role == "cut"
    assert by["school"].sheets == ("One", "Two")
    assert by["region"].role == "filter"
    assert by["region"].sheets == ("One",)
    assert by["SUM(membership)"].role == "measure"
    assert by["SUM(membership)"].formula == "SUM([membership])"
    assert by["Tardy Group"].role == "cut"


def test_inventory_expands_code_groups_in_formulas():
    by = _by_name(workbook_fields.workbook_inventory(_workbook()))

    assert "[tardy_code: Tardy = T, ET]" in by["Tardy Rate"].formula
    assert "[tardy_code: Tardy = T, ET]" in by["Tardy Group"].formula


def test_inventory_marks_parameters_urls_and_identity_fields_presentation():
    by = _by_name(workbook_fields.workbook_inventory(_workbook()))

    assert by["Cap"].role == "parameter"
    assert by["Cap"].presentation
    assert by["Open Link"].presentation
    assert by["Mine"].presentation
    assert not by["Tardy Rate"].presentation
    assert not by["school"].presentation


def test_inventory_survives_odd_xml():
    xml = _twb(
        "<worksheet><table><view/></table></worksheet>"
        "<worksheet name='Empty'/>"
        + _sheet("Odd", "<column-instance derivation='Sum'/>", rows="[bad ref]")
    )

    assert workbook_fields.workbook_inventory(xml) == []


def test_inventory_keeps_each_formula_of_calcs_sharing_a_caption():
    xml = f"""<workbook><datasources>
      <datasource name='a'><column caption='Rate' name='[Calc_A]' role='measure'>
        <calculation class='tableau' formula='SUM([x])' /></column></datasource>
      <datasource name='b'><column caption='Rate' name='[Calc_B]' role='measure'>
        <calculation class='tableau' formula='AVG([y])' /></column>
        <column caption='Rate' name='[raw]' role='measure' /></datasource>
    </datasources><worksheets>
      {
        _sheet(
            "S",
            _dep("Calc_A", "User", "usr", "measure", "Rate")
            + _dep("Calc_B", "User", "usr", "measure", "Rate")
            + _dep("raw", "Sum", "sum", "measure", "Rate"),
            cols="[a].[usr:Calc_A:nk] [b].[usr:Calc_B:nk] [b].[sum:raw:qk]",
        )
    }
    </worksheets></workbook>"""

    formulas = {u.name: u.formula for u in workbook_fields.workbook_inventory(xml)}

    assert formulas == {
        "Calc_A": "SUM([x])",
        "Calc_B": "AVG([y])",
        "SUM(raw)": "SUM([raw])",
    }


def test_inventory_shows_the_formula_inside_an_aggregated_calc():
    xml = _twb(
        _sheet(
            "S",
            _dep("Calc_1", "Sum", "sum", "measure", "Tardy Rate"),
            cols="[ds].[sum:Calc_1:qk]",
        ),
        _CALC_COLUMNS,
    )

    (use,) = workbook_fields.workbook_inventory(xml)

    assert use.name == "SUM(Calc_1)"
    assert use.caption == "SUM(Tardy Rate)"
    assert use.formula.startswith("SUM(SUM(IIF(")
    assert "[tardy_code: Tardy = T, ET]" in use.formula


def test_inventory_shows_the_groups_of_a_code_group_on_a_shelf():
    xml = _twb(
        _sheet(
            "S", _dep("tardy_code", "None", "none"), rows="[ds].[none:tardy_code:nk]"
        )
    )

    (use,) = workbook_fields.workbook_inventory(xml)

    assert use.role == "cut"
    assert use.formula == "Tardy = T, ET"


def test_inventory_lists_a_code_group_used_only_as_a_filter():
    from pathlib import Path

    xml = (Path(__file__).parent / "fixtures" / "dki_grid.twb").read_text()

    by = _by_name(workbook_fields.workbook_inventory(xml))

    assert by["Discipline"].role == "filter"
    assert by["Discipline"].sheets == ("Mastery Grid", "Mastery by Week")
    assert by["Discipline"].formula == "ELA = English 100, Text Study; Math = Algebra I"


def test_inventory_lists_a_measure_shown_only_through_measure_values():
    xml = _twb(
        _sheet(
            "S",
            _dep("school", "None", "none")
            + _dep("Calc_1", "User", "usr", "measure", "Tardy Rate"),
            rows="[ds].[none:school:nk]",
            cols="[ds].[:Measure Names]",
            body=_measure_names_filter("avg:is_far_below:qk", "usr:Calc_1:qk"),
        ),
        _CALC_COLUMNS,
    )

    uses = _by_name(workbook_fields.workbook_inventory(xml))

    assert uses["AVG(is_far_below)"].role == "measure"
    assert uses["AVG(is_far_below)"].sheets == ("S",)
    assert uses["Tardy Rate"].role == "measure"
    assert "Measure Names" not in uses


def test_inventory_skips_measures_a_measure_names_filter_excludes():
    xml = _twb(
        _sheet(
            "S",
            _dep("school", "None", "none"),
            rows="[ds].[none:school:nk]",
            body=_measure_names_filter("avg:is_far_below:qk", function="except"),
        )
    )

    assert "AVG(is_far_below)" not in _by_name(workbook_fields.workbook_inventory(xml))


def test_inventory_lists_a_group_on_a_mark_card():
    xml = _twb(
        _sheet(
            "S",
            _dep("school", "None", "none"),
            rows="[ds].[none:school:nk]",
            body="<encodings><color column='[ds].[tardy_code]' /></encodings>",
        )
    )

    uses = _by_name(workbook_fields.workbook_inventory(xml))

    assert uses["tardy_code"].role == "cut"


def test_inventory_lists_a_group_on_a_row_shelf_without_a_derivation():
    xml = _twb(_sheet("S", "", rows="[ds].[tardy_code]"))

    (use,) = workbook_fields.workbook_inventory(xml)

    assert (use.caption, use.role) == ("tardy_code", "cut")
