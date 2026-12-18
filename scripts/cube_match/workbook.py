"""Read a Tableau workbook offline: its published sheets, filters, parameters
and calculations."""

from __future__ import annotations

import hashlib
import html
import re

# trunk-ignore(bandit/B405): types only; parsing goes through defusedxml
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

import defusedxml.ElementTree as SafeET

_ENUMERATION = "{http://www.tableausoftware.com/xml/user}ui-enumeration"

# A shelf or filter column reference: [datasource].[derivation:field:type].
_REF = re.compile(
    r"\[(?P<ds>[^\]]+)\]\.\[(?:[^:\]]*:)?(?P<field>[^:\]]+)(?::[^\]]*)?\]"
)


@dataclass
class SheetInfo:
    """One worksheet on a published dashboard.

    Attributes:
        name: The worksheet's name.
        dashboards: The published dashboards it sits on.
        filters: Each filter as `{caption, field, kind, values, exclude}`;
            `kind` is `categorical` or `range`, a range's `values` are its min
            and max, `exclude` marks a selection of everything but `values`, and
            None stands for the null member.
        parameters: The workbook's parameter captions.
        fields: Field captions on the sheet's shelves.
        calcs: Calculated fields the sheet's datasources define, caption to
            formula.
        fingerprint: The sha256 of every calculation and parameter value the
            sheet itself depends on (its `datasource-dependencies`), so a
            republish that leaves the sheet's logic alone changes nothing.
    """

    name: str
    dashboards: list[str] = field(default_factory=list)
    filters: list[dict] = field(default_factory=list)
    parameters: list[str] = field(default_factory=list)
    fields: list[str] = field(default_factory=list)
    calcs: dict[str, str] = field(default_factory=dict)
    fingerprint: str = ""


def _bare(name: str) -> str:
    return name.strip("[]")


def _unquote(member: str) -> str:
    return (
        member[1:-1] if len(member) > 1 and member[0] == member[-1] == '"' else member
    )


def _columns(root: ET.Element) -> dict[tuple[str, str], ET.Element]:
    out = {}
    for ds in root.iterfind("./datasources/datasource"):
        for col in ds.iterfind("column"):
            out[(ds.get("name", ""), _bare(col.get("name", "")))] = col
    return out


def _caption(columns: dict, ds: str, name: str) -> str:
    col = columns.get((ds, name))
    return (col.get("caption") if col is not None else None) or name


def _published(root: ET.Element) -> dict[str, list[str]]:
    """Map each sheet on a non-hidden dashboard to those dashboards."""
    hidden = {
        w.get("name")
        for w in root.iterfind("./windows/window")
        if w.get("class") == "dashboard" and w.get("hidden") == "true"
    }
    out: dict[str, list[str]] = {}
    for dash in root.iterfind("./dashboards/dashboard"):
        name = dash.get("name", "")
        if name in hidden:
            continue
        for zone in dash.iter("zone"):
            sheet = zone.get("name")
            if sheet and name not in out.setdefault(sheet, []):
                out[sheet].append(name)
    return out


def _filters(ws: ET.Element, columns: dict) -> list[dict]:
    out = []
    for flt in ws.iter("filter"):
        m = _REF.fullmatch(flt.get("column", ""))
        if not m:
            continue
        name = m["field"]
        if flt.get("class") == "quantitative":
            values = [
                el.text for el in (flt.find("min"), flt.find("max")) if el is not None
            ]
            kind = "range"
        else:
            values = [
                None if g.get("member") == "%null%" else _unquote(g.get("member", ""))
                for g in flt.iter("groupfilter")
                if g.get("function") == "member"
            ]
            kind = "categorical"
        exclude = any(
            g.get("function") == "except" or g.get(_ENUMERATION) == "exclusive"
            for g in flt.iter("groupfilter")
        )
        out.append(
            {
                "caption": _caption(columns, m["ds"], name),
                "field": name,
                "kind": kind,
                "values": values,
                "exclude": exclude,
            }
        )
    return out


def _fingerprint(ws) -> str:
    parts = sorted(
        "|".join(
            [
                deps.get("datasource", ""),
                col.get("name", ""),
                col.get("value", ""),
                " ".join((calc.get("formula", "") if calc is not None else "").split()),
            ]
        )
        for deps in ws.iter("datasource-dependencies")
        for col in deps.iterfind("column")
        if (calc := col.find("calculation")) is not None or col.get("value")
    )
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]


def read(twb_xml: str) -> list[SheetInfo]:
    """Return the worksheets that sit on a published dashboard, in workbook order."""
    root = SafeET.fromstring(twb_xml)
    columns = _columns(root)
    published = _published(root)
    parameters = [
        col.get("caption") or _bare(col.get("name", ""))
        for (ds, _), col in columns.items()
        if ds == "Parameters"
    ]
    sheets = []
    for ws in root.iterfind("./worksheets/worksheet"):
        name = ws.get("name", "")
        if name not in published:
            continue
        used = {d.get("name") for d in ws.iter("datasource")}
        calcs = {
            col.get("caption") or key[1]: calc.get("formula", "")
            for key, col in columns.items()
            if key[0] in used and (calc := col.find("calculation")) is not None
        }
        shelf_text = " ".join(
            el.text or "" for el in ws.iter() if el.tag in ("rows", "cols")
        )
        fields = [
            _caption(columns, m["ds"], m["field"]) for m in _REF.finditer(shelf_text)
        ]
        sheets.append(
            SheetInfo(
                name=name,
                dashboards=published[name],
                filters=_filters(ws, columns),
                parameters=parameters,
                fields=fields,
                calcs=calcs,
                fingerprint=_fingerprint(ws),
            )
        )
    return sheets


def unhide(twb_xml: str, sheets: list[str]) -> str:
    """Remove `hidden='true'` from the named worksheets' windows, and nothing else.

    A worksheet shown only inside a dashboard has a hidden window, and Tableau
    publishes no view for it, so it cannot be exported until it is unhidden.
    The text is edited in place, so the rest of the file stays byte for byte.
    """
    wanted = set(sheets)

    def fix(m: re.Match) -> str:
        tag = m.group(0)
        name = re.search(r"name=(['\"])(.*?)\1", tag)
        if "class='worksheet'" not in tag and 'class="worksheet"' not in tag:
            return tag
        if not name or html.unescape(name.group(2)) not in wanted:
            return tag
        return re.sub(r"\s+hidden=(['\"])true\1", "", tag)

    return re.sub(r"<window\b[^>]*>", fix, twb_xml)
