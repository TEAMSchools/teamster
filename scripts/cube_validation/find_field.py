"""Find candidate Tableau comparisons for a Cube measure.

Reads the dbt Tableau exposures and each workbook's calculated fields and
aggregated raw fields, then ranks them by how many name tokens they share with
the measure and its SQL. It also reads a sheet's shape: shelves, export form,
filters and displayed decimals. `find_field` runs the `find-field` command.
Nothing is written: it prints the candidates and each listed sheet's shape, and
the analyst confirms each one.
"""

from __future__ import annotations

import re

# trunk-ignore(bandit/B405): workbook XML comes from the org's own Tableau server over authenticated REST; ElementTree resolves no external entities
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import tableauserverclient as TSC
import yaml

from .config import ViewConfig
from .cube_client import Cube
from .pipeline import Refusal, measure_expression, member_name
from .tableau import (
    NOT_CHECKED,
    NOT_PUBLISHED,
    Tableau,
    bare_name,
    displayed_decimals,
    published_sheets,
    unquote,
    worksheet,
)

TOP_N = 5
MIN_TOKEN_LENGTH = 3
SQL_KEYWORDS = frozenset(
    {
        "select",
        "from",
        "where",
        "case",
        "when",
        "then",
        "else",
        "end",
        "sum",
        "avg",
        "count",
        "and",
        "or",
        "not",
        "null",
        "is",
        "as",
        "distinct",
        "nullif",
        "cast",
    }
)
_REF = re.compile(r"""ref\(\s*["']([^"']+)["']\s*\)""")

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
# Filter fields whose chosen values `find-field` prints. Any other field's values
# stay hidden: they can name a person, and a printed value gets copied.
SHOWN_FILTER_FIELDS = frozenset(
    {
        "academic_year",
        "region",
        "enroll_status",
        "grade_level",
        "school_level",
        "school_abbreviation",
        "term",
        "response_type",
        "module_type",
        "is_normed_scope",
    }
)
_BRACKETED = re.compile(r"\[([^\[\]]+)\]")
# A calculation that hands its arguments to the database or an external script
# returns values the bracketed columns do not account for.
_PASS_THROUGH = re.compile(r"\b(RAWSQL\w*|SCRIPT_\w+)\s*\(", re.IGNORECASE)
_PARAMETER_REF = re.compile(r"\[Parameters\]\.\[[^\[\]]+\]")


@dataclass(frozen=True)
class Exposure:
    name: str
    label: str
    luid: str
    models: list[str]


class ExposureList(list[Exposure]):
    """Parsed exposures; `skipped` names entries without a luid or models."""

    def __init__(self) -> None:
        super().__init__()
        self.skipped: list[str] = []


@dataclass(frozen=True)
class Calc:
    caption: str
    formula: str
    worksheets: list[str]
    name: str = ""


@dataclass(frozen=True)
class Candidate:
    workbook_luid: str
    workbook_label: str
    worksheets: list[str]
    caption: str
    formula: str
    score: float


def tableau_exposures(path: Path) -> ExposureList:
    """Read the workbook luid and models of each Tableau exposure.

    The luid sits at `config.meta.dagster.asset.metadata.id`. An exposure
    missing the luid or `depends_on` is left out and named in `skipped`.

    Args:
        path: The exposures YAML file.

    Returns:
        The usable exposures, in file order.
    """
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out = ExposureList()
    for entry in doc.get("exposures") or []:
        name = str(entry.get("name", ""))
        luid = _dig(entry, "config", "meta", "dagster", "asset", "metadata", "id")
        models = [
            m.group(1)
            for dep in entry.get("depends_on") or []
            if (m := _REF.search(str(dep)))
        ]
        if not luid or not models:
            out.skipped.append(name)
            continue
        out.append(Exposure(name, str(entry.get("label", name)), str(luid), models))
    return out


def _dig(node: object, *keys: str) -> object:
    for key in keys:
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    return node


def parse_workbook(twb_xml: str | ET.Element) -> ET.Element:
    """A workbook's root element. A root passed in comes back as is, so a
    caller reading several sheets of one workbook parses it once."""
    if isinstance(twb_xml, ET.Element):
        return twb_xml
    # trunk-ignore(bandit/B314): workbook XML comes from the org's own Tableau server over authenticated REST; ElementTree resolves no external entities
    return ET.fromstring(twb_xml)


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
    # trunk-ignore(bandit/B314): workbook XML comes from the org's own Tableau server over authenticated REST; ElementTree resolves no external entities
    root = ET.fromstring(twb_xml)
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
    # trunk-ignore(bandit/B314): workbook XML comes from the org's own Tableau server over authenticated REST; ElementTree resolves no external entities
    root = ET.fromstring(twb_xml)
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


def null_mode(filter_el: ET.Element) -> str | None:
    """`non-null` or `null` for a quantitative filter set to one, else None."""
    if filter_el.get("class") != "quantitative":
        return None
    mode = filter_el.get("included-values")
    return mode if mode in ("non-null", "null") else None


def restricts(filter_el: ET.Element) -> bool:
    """True when a filter is set to chosen values, a range or a null mode, not All.

    The Measure Names filter picks which values a Measure Values card shows
    (`measure_values_refs`), so it narrows no rows."""
    if is_measure_names(filter_el):
        return False
    if filter_el.get("class") == "quantitative":
        return null_mode(filter_el) is not None or any(
            c.tag in ("min", "max") for c in filter_el
        )
    top = filter_el.find("groupfilter")
    if top is None:
        return False
    # `level-members` is every member of the level, whatever `ui-enumeration`
    # the filter card shows.
    return top.get("function") != "level-members"


@dataclass(frozen=True)
class SheetShape:
    rows: list[str]
    cols: list[str]
    long_export: bool
    filters: list[str] = field(default_factory=list)
    decimals: dict[str, int] = field(default_factory=dict)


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


def _ref_caption(m: re.Match, caption: dict[str, str]) -> str | None:
    """A shelf or format ref as the sheet shows it: `SUM(Membership)`, `# Tardy`."""
    name = caption.get(m["name"], m["name"])
    if m["deriv"] in ("usr", "none", ""):
        return name
    agg = AGG_PREFIXES.get(m["deriv"])
    return f"{agg}({name})" if agg else None


def calc_chain(name: str, formulas: dict[str, str]) -> list[str]:
    """`name` and every calculation it reads, through other calculations, each
    once, in the order reached.

    Every bracketed name in `formulas` is followed, including one inside a
    parameter ref when a calculation shares its name. A check that refuses on
    what it finds (`_chain_unresolvable`) wants that reach; `columns_read`
    passes formulas with parameter refs removed, since a column it names can
    let a filter's values print.

    Args:
        name: The field's bare name.
        formulas: Each calculation's formula by bare name.
    """
    seen: list[str] = []
    todo = [name]
    while todo:
        current = todo.pop()
        if current in seen:
            continue
        seen.append(current)
        todo += [
            r for r in _BRACKETED.findall(formulas.get(current, "")) if r in formulas
        ]
    return seen


def columns_read(name: str, formulas: dict[str, str]) -> tuple[str, ...]:
    """The datasource columns `name` reads through calculations, parameters left
    out; `name` itself when it is no calculation.
    """
    if name not in formulas:
        return (name,)
    # A parameter's name can match a calculation's; never follow it there.
    bare = {k: _PARAMETER_REF.sub("", v) for k, v in formulas.items()}
    return tuple(
        dict.fromkeys(
            ref
            for current in calc_chain(name, bare)
            for ref in _BRACKETED.findall(bare.get(current, ""))
            if ref not in formulas
        )
    )


def _chain_unresolvable(name: str, formulas: dict[str, str]) -> bool:
    # `]]` escapes a `]` in a name, which `_BRACKETED` would cut short.
    return any(
        USER_FUNCTION.search(formula)
        or _PASS_THROUGH.search(formula)
        or "]]" in formula
        for formula in (formulas.get(n, "") for n in calc_chain(name, formulas))
    )


def _level_field(level: str | None) -> str | None:
    """The bare field a groupfilter's `level` names, derivation stripped:
    `[none:region:nk]` and `[ds].[region]` both name `region`."""
    if not level:
        return None
    last = "[" + level.rsplit("].[", 1)[-1] if "].[" in level else level
    m = FIELD_REF.fullmatch(last)
    return m["name"] if m is not None else bare_name(last)


def shown_values(
    filter_el: ET.Element, field_name: str, formulas: dict[str, str]
) -> str | None:
    """A restricting filter's chosen values, or None when they stay hidden.

    Values print only when the field, or every column a calculation reads, is in
    `SHOWN_FILTER_FIELDS`. A calculation whose columns cannot be worked out, or
    that reads the viewer's identity or passes columns to RAWSQL or a script, stays
    hidden, as does a filter holding a member of any level but `field_name`.
    """
    columns = columns_read(field_name, formulas)
    if not columns or not all(c in SHOWN_FILTER_FIELDS for c in columns):
        return None
    if field_name in formulas and _chain_unresolvable(field_name, formulas):
        return None
    if any(
        _level_field(g.get("level")) != field_name
        for g in filter_el.iter("groupfilter")
        if g.get("member") is not None or g.get("level") is not None
    ):
        return None
    if filter_el.get("class") == "quantitative":
        if mode := null_mode(filter_el):
            return f"{mode} values only"
        bounds = {
            c.tag: (c.text or "").strip() for c in filter_el if c.tag in ("min", "max")
        }
        low, high = bounds.get("min"), bounds.get("max")
        if low and high:
            return f"from {low} to {high}"
        if low:
            return f"from {low}"
        if high:
            return f"up to {high}"
        return None
    members = ", ".join(
        unquote(g.get("member")) for g in filter_el.iter("groupfilter")
        if g.get("member") is not None
    )  # fmt: skip
    if not members:
        return None
    top = filter_el.find("groupfilter")
    if top is not None and top.get("function") == "except":
        return f"all except {members}"
    return members


def sheet_shape(twb_xml: str | ET.Element, sheet: str) -> SheetShape:
    """Read a sheet's shelves, export form, filters and displayed decimals.

    A filter set to chosen values or a range prints them only for a field in
    `SHOWN_FILTER_FIELDS` (a calculation: only when every column it reads is
    there); any other field's values stay hidden. A filter on a code group (a bin
    over a code column) is listed the same way: the sheet query applies it, or
    the comparison's `shelves: {clear_filters: [...]}` clears it. Permission
    fields and filters on aggregated values are left out. `twb_xml` may be
    the workbook already parsed (`parse_workbook`).

    Raises:
        ValueError: The workbook has no such worksheet.
    """
    root = parse_workbook(twb_xml)
    ws = worksheet(root, sheet)
    if ws is None:
        raise ValueError(f"the workbook has no worksheet {sheet!r}")
    caption, personal = sheet_fields(ws)
    groups = group_fields(ws)

    def shelf(tag: str) -> list[str]:
        text = " ".join(el.text or "" for el in ws.iter(tag))
        out = []
        for m in FIELD_REF.finditer(text):
            if not is_value(m):
                name = caption.get(m["name"], m["name"])
                if name not in out:
                    out.append(name)
        return out

    shelves = " ".join(el.text or "" for el in ws.iter() if el.tag in ("rows", "cols"))

    decimals: dict[str, int] = {}
    for fmt in ws.iter("format"):
        if fmt.get("attr") != "text-format":
            continue
        m = FIELD_REF.search(fmt.get("field") or "")
        shown = _ref_caption(m, caption) if m else None
        # An empty format sets no displayed decimals.
        if shown and fmt.get("value"):
            decimals.setdefault(shown, displayed_decimals(fmt.get("value") or ""))

    formulas = {bare_name(c.name): c.formula for c in calculated_fields(root)}
    filters = []
    for filter_el in ws.iter("filter"):
        field_name = filter_field(filter_el.get("column") or "", groups)
        if field_name is None or field_name in personal:
            continue
        name = caption.get(field_name, field_name)
        if not restricts(filter_el):
            filters.append(f"{name}: All")
        elif (shown := shown_values(filter_el, field_name, formulas)) is not None:
            filters.append(f"{name}: {shown} (narrows the sheet)")
        elif mode := null_mode(filter_el):
            filters.append(f"{name}: {mode} values only (narrows the sheet)")
        elif filter_el.get("class") == "quantitative":
            filters.append(f"{name}: a range (narrows the sheet)")
        else:
            filters.append(
                f"{name}: chosen values hidden (narrows the sheet); "
                "decide whether the sheet query needs it"
            )

    return SheetShape(
        rows=shelf("rows"),
        cols=shelf("cols"),
        long_export="[:Measure Names]" in shelves,
        # A date can carry 2 filters (a part and a range) that read the same.
        filters=list(dict.fromkeys(filters)),
        decimals=decimals,
    )


def is_measure_names(filter_el: ET.Element) -> bool:
    """Whether a filter is the sheet's Measure Names filter."""
    return (filter_el.get("column") or "").endswith("].[:Measure Names]")


def shown_measures(filter_el: ET.Element) -> list[str]:
    """The members a Measure Names filter shows, quoted like refs; none for an
    `except` filter, which names the measures it hides instead."""
    top = filter_el.find("groupfilter")
    if top is not None and top.get("function") == "except":
        return []
    return [
        gf.get("member") or ""
        for gf in filter_el.iter("groupfilter")
        if gf.get("member")
    ]


def measure_values_refs(ws: ET.Element) -> list[str]:
    """The field references the sheet's Measure Names filter shows: the values
    a Measure Values card shows, which no shelf or mark names."""
    return [
        m for f in ws.iter("filter") if is_measure_names(f) for m in shown_measures(f)
    ]


def text_values(twb_xml: str, sheet: str) -> set[str]:
    """Export names (lowercase) of the sheet's value fields that are text.

    A string field read as `attr` shows a word, not a number. A count of one
    (`cnt`, `ctd`, `cntd`) is numeric whatever the field's type.

    Raises:
        ValueError: The workbook has no such worksheet.
    """
    # trunk-ignore(bandit/B314): workbook XML comes from the org's own Tableau server over authenticated REST; ElementTree resolves no external entities
    root = ET.fromstring(twb_xml)
    ws = worksheet(root, sheet)
    if ws is None:
        raise ValueError(f"the workbook has no worksheet {sheet!r}")
    caption, _ = sheet_fields(ws)
    datatype: dict[str, str] = {}
    for col in [*root.iter("column"), *ws.iter("column")]:
        name = bare_name(col.get("name") or "")
        caption.setdefault(name, col.get("caption") or name)
        datatype[name] = col.get("datatype") or datatype.get(name, "")
    refs = [el.text or "" for tag in ("rows", "cols") for el in ws.iter(tag)]
    refs += [el.get("column") or "" for enc in ws.iter("encodings") for el in enc]
    refs += measure_values_refs(ws)
    return {
        (caption.get(m["name"]) or m["name"]).lower()
        for text in refs
        for m in FIELD_REF.finditer(text)
        if is_value(m)
        and m["deriv"] not in ("cnt", "ctd", "cntd")
        and datatype.get(m["name"]) == "string"
    }


def name_tokens(text: str) -> set[str]:
    parts = re.split(r"[^A-Za-z0-9]+", text.lower())
    return {p for p in parts if len(p) >= MIN_TOKEN_LENGTH and p not in SQL_KEYWORDS}


def rank(
    measure: str,
    member_sql: str,
    calcs: list[Calc],
    workbook_luid: str = "",
    workbook_label: str = "",
    *,
    caption: str | None = None,
    limit: int | None = TOP_N,
) -> list[Candidate]:
    """Rank one workbook's fields against a measure.

    The score is the shared tokens over the union of the measure's and the SQL's
    tokens (0 to 1). A token found in the formula counts the same as one in
    the caption. A field whose caption contains `caption` (the name the
    dashboard shows) gains 1, so it ranks first even with no shared token.

    Args:
        measure: The Cube measure name.
        member_sql: The SQL expression behind the measure.
        calcs: The workbook's calculated fields.
        workbook_luid: Carried onto each candidate.
        workbook_label: Carried onto each candidate.
        caption: The dashboard's name for the measure, matched without case.
        limit: How many to return; None returns every candidate.

    Returns:
        Up to `limit` candidates with a score above 0, best first, ties by
        caption.
    """
    wanted = name_tokens(measure) | name_tokens(member_sql)
    if not wanted and not caption:
        return []
    scored = []
    for calc in calcs:
        shared = wanted & (name_tokens(calc.caption) | name_tokens(calc.formula))
        boost = 1.0 if caption and caption.lower() in calc.caption.lower() else 0.0
        if shared or boost:
            scored.append(
                Candidate(
                    workbook_luid,
                    workbook_label,
                    calc.worksheets,
                    calc.caption,
                    calc.formula,
                    boost + (len(shared) / len(wanted) if wanted else 0.0),
                )
            )
    scored.sort(key=lambda c: (-c.score, c.caption))
    return scored if limit is None else scored[:limit]


def find_field(
    cfg: ViewConfig,
    measure: str,
    *,
    cube: Cube,
    tbl: Tableau | None,
    exposures_path: Path,
    only: list[str],
    caption: str | None = None,
    limit: int | None = TOP_N,
    twb_path: Path | None = None,
) -> list[Candidate]:
    """Print workbook fields ranked against a measure, then each listed sheet's
    shape: shelves, export form, displayed decimals and filters.

    Calculated fields and aggregated raw fields both rank; a formula that uses a
    code group shows its codes. `caption` boosts the dashboard's name for the
    measure; `limit` None prints every candidate. With `twb_path` the one local
    workbook is read instead of the exposures' downloads, and `tbl` is unused.
    A sheet no dashboard viewer sees is marked unpublished; from a local
    workbook the server's views are not asked, so it says published is not
    checked.
    """
    compiled = cube.compiled({"measures": [member_name(cfg.view, measure)]})
    member_sql = measure_expression(compiled.sql, cfg.view, measure)

    found: list[Candidate] = []
    twbs: dict[str, str] = {}
    workbooks = (
        [(str(twb_path), twb_path.name, twb_path.read_text(encoding="utf-8"))]
        if twb_path is not None
        else _exposure_workbooks(tbl, exposures_path, only)
    )
    for luid, label, twb in workbooks:
        twbs[luid] = twb
        found += rank(
            measure,
            member_sql,
            calculated_fields(twb) + aggregated_fields(twb),
            workbook_luid=luid,
            workbook_label=label,
            caption=caption,
            limit=None,
        )

    found.sort(key=lambda c: (-c.score, c.workbook_label, c.caption))
    found = found if limit is None else found[:limit]
    if not found:
        print(f"No candidates for {measure}.")
    for c in found:
        formula = explain_bins(" ".join(c.formula.split()), bins(twbs[c.workbook_luid]))
        print(
            f"{c.score:.2f}  {c.workbook_label} ({c.workbook_luid})  "
            f"{c.caption!r} on {', '.join(c.worksheets) or 'no sheet'}: {formula}"
        )
    # A local workbook's views are not on the server: published is not checked.
    views = tbl.view_names if twb_path is None and tbl is not None else None
    _print_sheets(found, twbs, views)
    return found


def _exposure_workbooks(
    tbl: Tableau | None, exposures_path: Path, only: list[str]
) -> Iterator[tuple[str, str, str]]:
    """Download each Tableau exposure's workbook: luid, label and XML."""
    if tbl is None:
        raise Refusal("find-field needs a Tableau session or a local --twb")
    exposures = tableau_exposures(exposures_path)
    if exposures.skipped:
        print(
            f"Skipped exposures without a luid or models: {', '.join(exposures.skipped)}"
        )
    for exposure in exposures:
        if only and exposure.name not in only:
            continue
        if not exposure.luid:
            print(f"Skipped {exposure.name}: empty luid")
            continue
        try:
            twb = tbl.download_twb(exposure.luid)
        except (
            TSC.ServerResponseError,
            zipfile.BadZipFile,
            ValueError,
            OSError,
        ) as exc:
            print(f"Could not read {exposure.label}: {type(exc).__name__}: {exc}")
            continue
        yield exposure.luid, exposure.label, twb


def _print_sheets(
    found: list[Candidate],
    twbs: dict[str, str],
    views: Callable[[str], set[str]] | None = None,
) -> None:
    """Print each listed sheet's shape. `views` lists a workbook's views on
    the server; without it (a local workbook) published is not checked."""
    sheets = list(
        dict.fromkeys(
            (c.workbook_luid, c.workbook_label, s) for c in found for s in c.worksheets
        )
    )
    if not sheets:
        return
    print("\nSheets:" if views else f"\nSheets ({NOT_CHECKED}):")
    roots = {
        luid: parse_workbook(twbs[luid])
        for luid in dict.fromkeys(luid for luid, _, _ in sheets)
    }
    # Per workbook, its published sheets or why they could not be asked.
    published: dict[str, set[str] | str] = {}
    for luid, root in roots.items():
        if views is None:
            continue
        try:
            published[luid] = published_sheets(root, views(luid))
        except TSC.ServerResponseError as exc:
            published[luid] = f"Tableau answered {exc.code} {exc.summary}"
    for luid, label, sheet in sheets:
        shape = sheet_shape(roots[luid], sheet)
        print(
            f"  {sheet} ({label}): rows {', '.join(shape.rows) or 'none'}; "
            f"columns {', '.join(shape.cols) or 'none'}"
        )
        seen = published.get(luid)
        if isinstance(seen, str):
            print(f"    published: not checked: {seen}")
        elif seen is not None and sheet not in seen:
            print(f"    {NOT_PUBLISHED}")
        export = (
            "long (set sheet_field to a Measure Names value)"
            if shape.long_export
            else "wide"
        )
        print(f"    export: {export}")
        if shape.decimals:
            shown = ", ".join(f"{k} {v}" for k, v in shape.decimals.items())
            print(f"    decimals: {shown}")
        for line in shape.filters:
            print(f"    filter {line}")
