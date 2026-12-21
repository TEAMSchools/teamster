"""One row per dashboard field across the gap catalog, the workbook and Asana.

`catalog_rows` reads a dashboard's section of the gap catalog; `inventory`
joins it with the workbook's fields and the dashboard's Asana rows and names the
Cube member each field maps to, flagging where the sources disagree.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .members import Member
from .workbook_fields import AGG_PREFIXES, FieldUse


def catalog_rows(markdown: str, slug: str) -> list[dict]:
    """The `### Measures` and `### Dimensions` rows of one dashboard's section
    of the gap catalog, as `{"field", "kind", "status", "where"}`.

    The section is the one headed `## <Dashboard> (`<slug>`)`. `field` is the
    first column and the cells are kept as written; `status` and `where` are
    the columns with those headers, `""` when a table has none.
    """
    heading = re.compile(rf"^## .*\(`{re.escape(slug)}`\)\s*$")
    rows: list[dict] = []
    in_section = False
    kind = ""
    columns: dict[str, int] | None = None

    for line in markdown.splitlines():
        if line.startswith("## "):
            in_section = bool(heading.match(line))
            kind, columns = "", None
        elif not in_section:
            continue
        elif line.startswith("#"):
            title = line.lstrip("#").strip().lower()
            kind = {"measures": "measure", "dimensions": "dimension"}.get(title, "")
            columns = None
        elif kind and line.startswith("|"):
            cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]]
            if columns is None:
                columns = {c.lower(): i for i, c in enumerate(cells)}
            elif not all(set(c) <= set("-: ") for c in cells):
                cells += [""] * (len(columns) - len(cells))
                rows.append(
                    {
                        "field": cells[0],
                        "kind": kind,
                        "status": cells[columns["status"]]
                        if "status" in columns
                        else "",
                        "where": cells[columns["where"]] if "where" in columns else "",
                    }
                )

    return rows


@dataclass(frozen=True)
class InventoryRow:
    """One field of a dashboard across the catalog, the workbook review and
    Asana. `member` is the Cube member it maps to ("" when none).
    `disagreement` says in plain words where the sources differ ("" when they
    agree)."""

    field: str
    kind: str
    member: str
    sources: tuple[str, ...]
    disagreement: str


_AGG_CAPTION = re.compile(
    "(?:" + "|".join(AGG_PREFIXES.values()) + r")\((.*)\)", re.IGNORECASE
)
_CATALOG_STATUSES = ("cube-covered", "mart-ready", "mart-missing", "workbook-only")
_MEMBER_REF = re.compile(r"`(\w+\.\w+)`")


def _plain(text: str) -> str:
    """`text` without backticks, bold marks or parentheticals, trimmed."""
    text = text.replace("`", "").replace("**", "")
    while (stripped := re.sub(r"\([^()]*\)", "", text)) != text:
        text = stripped
    return " ".join(text.split())


def _catalog_names(field: str) -> list[str]:
    """The names a catalog first cell lists: split on commas and slashes after
    the parentheticals are stripped, so `Tier (A/B), Is Low` is 2 names."""
    return [n for part in re.split(r"[,/]", _plain(field)) if (n := part.strip())]


def _cell_matches(field: str, name: str) -> bool:
    """Whether a catalog first cell names `name`.

    The whole cell and its first comma fragment match by containment. Later
    fragments (after a comma or slash) match only an equal name, so a note such
    as `overall/standard toggle` does not pull in every field containing
    `overall`.
    """
    whole = _plain(field)
    first = whole.split(",", 1)[0].strip()
    return (
        _same_field(whole, name)
        or _same_field(first, name)
        or any(n.lower() == name.lower() for n in _catalog_names(field))
    )


def _caption_name(caption: str) -> str:
    """A review caption to match on; `SUM(x)` matches as `x`, not as `SUM`."""
    if m := _AGG_CAPTION.fullmatch(caption.strip()):
        return _plain(m[1])
    return _plain(caption)


def _same_field(a: str, b: str) -> bool:
    """Whether either text contains the other, ignoring case, on word
    boundaries."""
    a, b = a.lower(), b.lower()

    def inside(needle: str, hay: str) -> bool:
        return bool(re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", hay))

    return bool(a and b) and (inside(a, b) or inside(b, a))


def _statuses(texts: list[str]) -> set[str]:
    lowered = " ".join(texts).lower()
    return {s for s in _CATALOG_STATUSES if s in lowered}


def _find_member(
    found: list[Member], wheres: list[str], bare: str, caption: str, kind: str
) -> tuple[str, bool]:
    """The member for a field and whether different members matched by name or
    title.

    A backticked `cube.member` in a catalog `where` cell wins: it resolves to
    the first member named exactly so, else the first whose short name (after
    the last dot) is `member` or `<cube>_<member>`, since a viewer's `/meta`
    lists views, which name a member without its cube or prefix it. Then a
    member whose short name is `bare`, then one titled `caption`. All three
    count only members of the field's `kind` when it has one, so a reference to
    the source column's dimension does not stand in for a measure. A view
    repeats its cube's measures, so views are used only when no cube matches. Several members
    with the same short name (one dimension on several views) count as the
    first of them.
    """

    def short(m: Member) -> str:
        return m.name.rsplit(".", 1)[-1]

    def of_kind(members: list[Member]) -> list[Member]:
        if not kind:
            return members
        return [m for m in members if (m.kind == "dimension") == (kind == "dimension")]

    found = of_kind(found)
    by_name = {m.name: m for m in found}
    for where in wheres:
        for ref in _MEMBER_REF.findall(where):
            if ref in by_name:
                return ref, False
            cube, member = ref.split(".", 1)
            if hit := next(
                (m for m in found if short(m) in (member, f"{cube}_{member}")), None
            ):
                return hit.name, False

    def pick(hits: list[Member]) -> tuple[str, bool] | None:
        hits = [m for m in hits if not m.view] or hits
        if not hits:
            return None
        return (
            (hits[0].name, False) if len({short(m) for m in hits}) == 1 else ("", True)
        )

    by_short = [m for m in found if short(m) == bare]
    by_title = [m for m in found if m.title.lower() == caption.lower() != ""]
    return pick(by_short) or pick(by_title) or ("", False)


def inventory(
    catalog: list[dict],
    review: list[FieldUse],
    asana: list[dict],
    found: list[Member],
) -> list[InventoryRow]:
    """One row per field across the catalog, the workbook review and Asana.

    The review list is the backbone: a catalog or Asana row joins a review
    field when either name contains the other (see `_cell_matches` for how a
    catalog first cell is read). Rows that match no review field,
    and Asana rows matching no catalog row either, become rows of their own.
    A field the review marks as presentation is left out, with whatever
    catalog or Asana rows name it. A catalog row that joins more than one review
    field is noted on each. Deferred Asana items are listed and marked, not
    dropped.
    """
    joined = {id(r): False for r in catalog}
    fields_of = {id(r): 0 for r in catalog}
    groups = []  # (review field | None, catalog rows, asana rows)

    for use in review:
        name = _caption_name(use.caption)
        rows = [r for r in catalog if _cell_matches(r["field"], name)]
        for r in rows:
            joined[id(r)] = True
            if not use.presentation:
                fields_of[id(r)] += 1
        groups.append([use, rows, []])

    for r in catalog:
        if not joined[id(r)]:
            groups.append([None, [r], []])

    for item in asana:
        name = _plain(item["field"])
        hits = [
            g
            for g in groups
            if g[0] is not None and _same_field(_caption_name(g[0].caption), name)
        ] or [
            g
            for g in groups
            if g[0] is None and g[1] and _cell_matches(g[1][0]["field"], name)
        ]
        if hits:
            for g in hits:
                g[2].append(item)
        else:
            groups.append([None, [], [item]])

    rows_out = []
    for use, cat_rows, asana_rows in groups:
        if use is not None and use.presentation:
            continue

        if use is not None:
            field = use.caption
            kind = "measure" if use.role == "measure" else "dimension"
            bare = _AGG_CAPTION.fullmatch(use.name.strip())
            bare = bare[1] if bare else use.name
            caption = _caption_name(use.caption)
        elif cat_rows:
            field = _plain(cat_rows[0]["field"]) or cat_rows[0]["field"]
            kind = cat_rows[0]["kind"]
            bare = ""
            caption = field
        else:
            field = asana_rows[0]["field"]
            kind = ""
            bare = ""
            caption = _plain(field)

        sources = tuple(
            label
            for label, present in (
                ("catalog", bool(cat_rows)),
                ("review", use is not None),
                ("asana", bool(asana_rows)),
            )
            if present
        )

        member, several = "", False
        if kind or not cat_rows:
            member, several = _find_member(
                found, [r["where"] for r in cat_rows], bare, caption, kind
            )

        notes = []
        if len(sources) == 1 and sources[0] != "review":
            notes.append(f"only in {sources[0]}")
        elif use is not None and not cat_rows:
            notes.append("not in catalog")

        statuses = _statuses([r["status"] for r in cat_rows])
        if not member and not several and kind:
            other = "measure" if kind == "dimension" else "dimension"
            named = next(
                (
                    m
                    for r in cat_rows
                    for ref in _MEMBER_REF.findall(r["where"])
                    for m in found
                    if m.kind == other
                    and m.name.rsplit(".", 1)[-1]
                    in (
                        ref.split(".", 1)[1],
                        f"{ref.split('.', 1)[0]}_{ref.split('.', 1)[1]}",
                    )
                ),
                None,
            )
            if named:
                notes.append(
                    f"catalog names {other} {named.name.rsplit('.', 1)[-1]}; "
                    f"no matching {kind}"
                )

        if several:
            notes.append(f"members named {bare or caption} on several cubes")
        elif statuses:
            if not member and "cube-covered" in statuses:
                notes.append("catalog says cube-covered, no member found")
            elif member and "cube-covered" not in statuses:
                first = next(s for s in _CATALOG_STATUSES if s in statuses)
                notes.append(f"catalog says {first}, member found")

        if any(fields_of[id(r)] > 1 for r in cat_rows):
            notes.append("catalog row matches several fields")

        if any(a.get("status") == "deferred" for a in asana_rows):
            notes.append("deferred in asana")

        rows_out.append(InventoryRow(field, kind, member, sources, "; ".join(notes)))

    return rows_out
