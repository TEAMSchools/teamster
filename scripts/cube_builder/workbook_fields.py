"""The fields a Tableau workbook uses, for the builder's inventory.

`workbook_inventory` lists every field a published or unpublished worksheet
uses, with its role, its formula (code groups spelled out) and its sheets, so
the Cube pieces a dashboard lacks can be planned.
"""

from __future__ import annotations

import re

# trunk-ignore(bandit/B405): types only; parsing goes through defusedxml
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass

import defusedxml.ElementTree as SafeET

# A shelf or filter field: `[derivation:name:type]`, with an optional `:N`.
# Measure Names, user filters and action filters have no derivation, so they
# never match.
FIELD_REF = re.compile(r"\[(?P<deriv>[a-z]*):(?P<name>[^\]]+?):[a-z]+(?::\d+)?\]")


# Derivations that aggregate a field; such a field is a value, not a cut.
AGGREGATES = {
    "sum", "avg", "cnt", "ctd", "cntd", "min", "max", "attr", "med", "usr",
    "std", "stp", "var", "vrp", "pcto", "pctd", "kurt", "skew", "collect",
}  # fmt: skip


# A field built on the viewer's identity is a permission, not a cut.
USER_FUNCTION = re.compile(
    r"\b(USERNAME|FULLNAME|USERDOMAIN|ISMEMBEROF|ISUSERNAME|ISFULLNAME|"
    r"USERATTRIBUTE|USERATTRIBUTEINCLUDES)\s*\(",
    re.IGNORECASE,
)


# Aggregations as a column-instance names them, and as its ref abbreviates them.
AGG_NAMES = {
    "Sum": "SUM", "Avg": "AVG", "Count": "COUNT", "CountD": "COUNTD",
    "Min": "MIN", "Max": "MAX", "Median": "MEDIAN",
}  # fmt: skip


AGG_PREFIXES = {
    "sum": "SUM", "avg": "AVG", "cnt": "COUNT", "ctd": "COUNTD",
    "min": "MIN", "max": "MAX", "med": "MEDIAN",
}  # fmt: skip


@dataclass(frozen=True)
class Calc:
    caption: str
    formula: str
    worksheets: list[str]
    name: str = ""


def parse_workbook(twb_xml: str | ET.Element) -> ET.Element:
    """A workbook's root element. A root passed in comes back as is, so a
    caller reading several sheets of one workbook parses it once."""
    if isinstance(twb_xml, ET.Element):
        return twb_xml
    return SafeET.fromstring(twb_xml)


def calculated_fields(twb_xml: str | ET.Element) -> list[Calc]:
    """List a workbook's calculated fields and the worksheets that use them.

    A calculated field is a `<column>` holding a `<calculation>` under a
    `<datasource>`. A worksheet uses it when its `<datasource-dependencies>`
    lists the column or an instance of it. XML escapes in formulas are decoded
    by the parser.

    Args:
        twb_xml: The text of a `.twb` file, or its parsed root.

    Returns:
        One `Calc` per distinct calculated field, ordered by caption.
    """
    root = parse_workbook(twb_xml)

    used_by: dict[str, set[str]] = {}
    for sheet in root.iter("worksheet"):
        sheet_name = sheet.get("name") or ""
        for deps in sheet.iter("datasource-dependencies"):
            for el in deps:
                ref = (
                    el.get("column") if el.tag == "column-instance" else el.get("name")
                )
                if ref:
                    used_by.setdefault(ref, set()).add(sheet_name)

    found: dict[str, Calc] = {}
    for datasource in root.iter("datasource"):
        for column in datasource.findall("column"):
            calc = column.find("calculation")
            name = column.get("name") or ""
            formula = calc.get("formula") if calc is not None else None
            if not formula or name in found:
                continue
            caption = column.get("caption") or name.strip("[]")
            found[name] = Calc(caption, formula, sorted(used_by.get(name, set())), name)
    return sorted(found.values(), key=lambda c: c.caption)


def bins(twb_xml: str) -> dict[str, str]:
    """Map each categorical bin (a code group) to its groups and codes.

    Returns:
        Bin name (as formulas name it) to text such as `Tardy = T, ET; Absent = A`.
    """
    root = SafeET.fromstring(twb_xml)
    out: dict[str, str] = {}
    for column in root.iter("column"):
        calc = column.find("calculation")
        if calc is None or calc.get("class") != "categorical-bin":
            continue
        groups = [
            f"{unquote(b.get('value'))} = "
            + ", ".join(unquote(v.text) for v in b.findall("value"))
            for b in calc.findall("bin")
        ]
        out.setdefault(bare_name(column.get("name") or ""), "; ".join(groups))
    return out


def explain_bins(formula: str, found: dict[str, str]) -> str:
    """Append the codes of each bin a formula uses, so its groups read plainly."""
    used = [name for name in found if f"[{name}]" in formula]
    if not used:
        return formula
    return formula + "  " + " ".join(f"[{name}: {found[name]}]" for name in used)


def aggregated_fields(twb_xml: str) -> list[Calc]:
    """List raw fields a sheet aggregates directly, such as `SUM(Membership)`.

    These are column-instances, not calculated fields, so `calculated_fields`
    misses them.
    """
    root = SafeET.fromstring(twb_xml)
    captions: dict[str, str] = {}
    calculated: set[str] = set()
    for column in root.iter("column"):
        name = column.get("name") or ""
        if column.get("caption"):
            captions.setdefault(name, column.get("caption") or "")
        if column.find("calculation") is not None:
            calculated.add(name)
    found: dict[tuple[str, str], set[str]] = {}
    for sheet in root.iter("worksheet"):
        for inst in sheet.iter("column-instance"):
            agg = AGG_NAMES.get(inst.get("derivation") or "")
            column = inst.get("column") or ""
            if agg and column not in calculated:
                found.setdefault((agg, column), set()).add(sheet.get("name") or "")
    return sorted(
        (
            Calc(
                f"{agg}({captions.get(column, bare_name(column))})",
                f"{agg}({column})",
                sorted(sheets),
                column,
            )
            for (agg, column), sheets in found.items()
        ),
        key=lambda c: c.caption,
    )


def is_value(m: re.Match) -> bool:
    """True for a ref to a value, not a cut: an aggregate, or a table
    calculation over one (`[cum:ctd:student_number:qk]` nests a derivation).
    """
    return m["deriv"] in AGGREGATES or ":" in m["name"]


# Calculation classes of a group (`categorical-bin`) or bin field. A filter
# names one bare (`[ds].[Discipline]`), with no derivation prefix.
GROUP_CLASSES = frozenset({"categorical-bin", "bin"})


def group_fields(ws: ET.Element) -> set[str]:
    """Bare names of the sheet's group and bin fields."""
    return {
        bare_name(col.get("name") or "")
        for col in ws.iter("column")
        if (calc := col.find("calculation")) is not None
        and calc.get("class") in GROUP_CLASSES
    }


def filter_field(column: str, groups: set[str]) -> str | None:
    """The bare field a filter's column names, or None for a value or a ref
    with no derivation prefix that names no group field.
    """
    m = FIELD_REF.search(column)
    if m is not None:
        return None if is_value(m) else m["name"]
    name = column.rsplit("].[", 1)[-1].rstrip("]") if "].[" in column else ""
    return name if name in groups else None


def sheet_fields(ws: ET.Element) -> tuple[dict[str, str], set[str]]:
    """A worksheet's field captions by bare name, and its identity-based fields."""
    caption: dict[str, str] = {}
    personal: set[str] = set()
    for col in ws.iter("column"):
        name = bare_name(col.get("name") or "")
        caption.setdefault(name, col.get("caption") or name)
        calc = col.find("calculation")
        if calc is not None and USER_FUNCTION.search(calc.get("formula") or ""):
            personal.add(name)
    return caption, personal


def bare_name(name: str) -> str:
    """A field name without its one pair of brackets: `[x]` reads `x`."""
    return name[1:-1] if name.startswith("[") and name.endswith("]") else name


def unquote(text: str | None) -> str:
    """A member value without its one pair of double quotes; None reads ""."""
    text = text or ""
    return text[1:-1] if len(text) > 1 and text[0] == text[-1] == '"' else text


@dataclass(frozen=True)
class FieldUse:
    """One workbook field and every worksheet that uses it.

    `role` is `measure`, `cut`, `filter` or `parameter`. `formula` has code
    groups expanded. `presentation` marks what Cube should not model: a
    parameter, a URL, or a field built on the viewer's identity.
    """

    caption: str
    name: str
    role: str
    formula: str
    sheets: tuple[str, ...]
    presentation: bool


_BARE_REF = re.compile(r"\[[^\]]+\]\.\[(?P<name>[^\]:]+)\]")
_ROLE_ORDER = ("parameter", "measure", "cut", "filter")


def _sheet_uses(ws: ET.Element, groups: set[str]) -> dict[tuple[str, str], str]:
    """A worksheet's fields as `(aggregation, bare name)`, each with the role the
    sheet gives it. The aggregation is `""` unless a raw field is aggregated.
    `groups` names the workbook's group and bin fields, which a filter names
    with no derivation prefix. A shelf names one the same way, and a Measure
    Names filter names its Measure Values measures as members.

    A cut wins over a filter on the same field, and a measure over both.
    """
    uses: dict[tuple[str, str], str] = {}

    def add(key: tuple[str, str], role: str) -> None:
        if key not in uses or _ROLE_ORDER.index(role) < _ROLE_ORDER.index(uses[key]):
            uses[key] = role

    roles = {
        bare_name(col.get("name") or ""): col.get("role") for col in ws.iter("column")
    }
    for col in ws.iter("column"):
        if col.get("param-domain-type"):
            add(("", bare_name(col.get("name") or "")), "parameter")

    def field_of(ref: str) -> tuple[tuple[str, str], str] | None:
        m = FIELD_REF.search(ref)
        if m is None:
            name = filter_field(ref, groups)
            return (("", name), "cut") if name else None
        if m["deriv"] in AGG_PREFIXES:
            return (AGG_PREFIXES[m["deriv"]], m["name"]), "measure"
        if m["deriv"] == "usr":
            # `usr` is also in AGGREGATES: it marks a calculation, whose role
            # says whether it aggregates.
            role = "measure" if roles.get(m["name"]) == "measure" else "cut"
            return ("", m["name"]), role
        if is_value(m):
            return None
        return ("", m["name"]), "cut"

    shelves = " ".join(
        [el.text or "" for el in ws.iter() if el.tag in ("rows", "cols")]
        + [el.get("column") or "" for enc in ws.iter("encodings") for el in enc]
    )
    for ref in FIELD_REF.finditer(shelves):
        if found := field_of(ref[0]):
            add(*found)
    # A group or bin on a shelf is a bare ref, which FIELD_REF never yields.
    for ref in _BARE_REF.finditer(shelves):
        if ref["name"] in groups:
            add(("", ref["name"]), "cut")

    shelf_fields = set(uses)
    for filter_el in ws.iter("filter"):
        column = filter_el.get("column") or ""
        if column.endswith("].[:Measure Names]"):
            # A measure shown only through Measure Values is named only as a
            # member of this filter, quoted like a ref. An `except` filter
            # names the measures it hides instead.
            top = filter_el.find("groupfilter")
            if top is not None and top.get("function") == "except":
                continue
            for member in filter_el.iter("groupfilter"):
                if found := field_of(unquote(member.get("member"))):
                    add(found[0], "measure")
            continue
        found = field_of(column)
        if found and found[0] not in shelf_fields:
            add(found[0], "filter")

    return uses


def workbook_inventory(twb_xml: str) -> list[FieldUse]:
    """Every field each worksheet uses, one entry per field, sheets merged.

    Fields are read the way `sheet_gaps` reads a sheet: shelves and encodings
    for measures and cuts, `filter` elements for filters (a code group's
    included, which a filter names with no derivation), and a datasource
    column with `param-domain-type` for a parameter. A field used in more than
    one role takes the first of parameter, measure, cut, filter. A worksheet
    without a name is read as `""`.

    Raises:
        xml.etree.ElementTree.ParseError: `twb_xml` is not XML.
    """
    root = SafeET.fromstring(twb_xml)
    calcs = {bare_name(c.name): c.formula for c in calculated_fields(twb_xml)}
    raw = {
        (c.formula.split("(", 1)[0], bare_name(c.name)): c.formula
        for c in aggregated_fields(twb_xml)
    }
    found_bins = bins(twb_xml)
    # A sheet can filter on a group it does not list among its own columns.
    groups = group_fields(root)

    def formula_of(agg: str, bare: str) -> str:
        if agg and bare in calcs:
            return f"{agg}({calcs[bare]})"
        if agg:
            return raw.get((agg, bare), "")
        return calcs.get(bare) or found_bins.get(bare, "")

    merged: dict[tuple[str, str], dict] = {}
    for ws in root.iter("worksheet"):
        sheet = ws.get("name") or ""
        caption, personal = sheet_fields(ws)
        for (agg, bare), role in _sheet_uses(ws, groups).items():
            shown = caption.get(bare, bare)
            entry = merged.setdefault(
                (agg, bare),
                {
                    "caption": f"{agg}({shown})" if agg else shown,
                    "role": role,
                    "sheets": set(),
                    "personal": False,
                },
            )
            if _ROLE_ORDER.index(role) < _ROLE_ORDER.index(entry["role"]):
                entry["role"] = role
            entry["sheets"].add(sheet)
            entry["personal"] |= bare in personal

    uses = []
    for (agg, bare), entry in merged.items():
        formula = explain_bins(formula_of(agg, bare), found_bins)
        presentation = (
            entry["role"] == "parameter"
            or entry["personal"]
            or "http" in formula.lower()
            or bool(USER_FUNCTION.search(formula))
        )
        uses.append(
            FieldUse(
                caption=entry["caption"],
                name=f"{agg}({bare})" if agg else bare,
                role=entry["role"],
                formula=formula,
                sheets=tuple(sorted(entry["sheets"])),
                presentation=presentation,
            )
        )
    return sorted(uses, key=lambda u: (u.caption.lower(), u.name))
