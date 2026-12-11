# /// script
# requires-python = ">=3.13"
# dependencies = ["pyyaml>=6.0", "ruamel.yaml>=0.18"]
# ///

"""Sync dbt mart YAML descriptions and contains_pii into Cube cube YAML files.

Reads each cube file under ``src/cube/model/cubes/``, locates the matching
dbt mart YAML via ``sql_table:``, and inserts dbt column descriptions onto
cube dimensions that lack them. Patches dimensions only — measures are
calculations and require hand-authored descriptions. Existing Cube
descriptions are preserved.

Also writes ``meta.contains_pii`` onto dimensions and measures; ``--check``
reports drift from either pass without writing.

Usage:
    uv run --with ruamel.yaml scripts/sync_cube_descriptions.py [--check]
"""

import argparse
import io
import re
import sys
from pathlib import Path

import yaml

_COLUMN_RE = re.compile(r"^[a-z_][a-z0-9_]*$")

_DBT_MART_DIRS: tuple[Path, ...] = (
    Path("src/dbt/kipptaf/models/marts/facts/properties"),
    Path("src/dbt/kipptaf/models/marts/dimensions/properties"),
    Path("src/dbt/kipptaf/models/marts/bridges/properties"),
)

_EXPECTED_SCHEMA = "kipptaf_marts"

_CUBE_MODEL_DIR = Path("src/cube/model/cubes")

_CUBE_VIEW_DIR = Path("src/cube/model/views")

# Measures of these types aggregate rows, so they carry no row-level PII.
# ``min`` and ``max`` are absent: over a string or date they return one row's
# value, so they take the tag of what their ``sql:`` reads (see
# ``VALUE_MEASURE_TYPES``). ``string``, ``time``, and ``boolean`` measures can
# expose a value and need a hand tag.
AGGREGATE_MEASURE_TYPES: frozenset[str] = frozenset(
    {
        "count",
        "count_distinct",
        "count_distinct_approx",
        "sum",
        "avg",
        "number",
    }
)

# Measures that return one row's value; tagged like an expression dimension.
VALUE_MEASURE_TYPES: frozenset[str] = frozenset({"min", "max"})


class UntaggedColumnError(ValueError):
    """A dimension reads a dbt column that has no ``contains_pii`` tag."""


class MissingMartYamlError(ValueError):
    """A cube reads a mart that has no dbt YAML, so its columns have no tags."""


_CUBE_COLUMN_RE = re.compile(r"\{CUBE\}\.`?([A-Za-z_]\w*)`?")
_MEMBER_REF_RE = re.compile(r"\{(?:([A-Za-z_]\w*)\.)?([A-Za-z_]\w*)\}")
_STRING_LITERAL_RE = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"")
_IDENTIFIER_RE = re.compile(r"[A-Za-z_]\w*")
# A qualified name (``other_table.col``) or a subquery keyword reads something
# outside the cube's mart, which no dbt tag covers.
_FOREIGN_READ_RE = re.compile(
    r"`?[A-Za-z_]\w*`?\.`?[A-Za-z_]|\b(?:SELECT|FROM)\b", re.IGNORECASE
)


class UnresolvedExpressionError(ValueError):
    """An expression reads something the script cannot tag, so ``false`` would
    be a guess."""


class UnresolvedViewMemberError(ValueError):
    """A view ``includes`` override with its own ``meta:`` names no member of
    its ``join_path`` cube, so its tag cannot be synced."""


def _load_dbt_columns(
    table: str,
    search_dirs: tuple[Path, ...] | list[Path] = _DBT_MART_DIRS,
) -> list[dict] | None:
    """Return the ``columns:`` list of model ``table`` from the first
    ``<table>.yml`` in ``search_dirs`` that defines it, else ``None``."""
    for d in search_dirs:
        path = Path(d) / f"{table}.yml"
        if not path.exists():
            continue
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for model in doc.get("models", []) or []:
            if model.get("name") == table:
                return model.get("columns", []) or []
    return None


def _load_dbt_descriptions(
    table: str,
    search_dirs: tuple[Path, ...] | list[Path] = _DBT_MART_DIRS,
) -> dict[str, str] | None:
    """Return ``{column_name: description}`` for non-empty descriptions of
    model ``table``, or ``None`` if no YAML defines it."""
    columns = _load_dbt_columns(table, search_dirs)
    if columns is None:
        return None
    out: dict[str, str] = {}
    for col in columns:
        desc = (col.get("description") or "").strip()
        if desc:
            out[col["name"]] = desc
    return out


def _load_dbt_pii_tags(
    table: str,
    search_dirs: tuple[Path, ...] | list[Path] = _DBT_MART_DIRS,
) -> dict[str, bool | None] | None:
    """Return ``{column_name: contains_pii}`` for every column of model
    ``table``, or ``None`` if no YAML defines it.

    The value is ``config.meta.contains_pii`` when it is a ``bool``, else
    ``None`` (untagged, string-typed, or set outside ``config.meta``).
    """
    columns = _load_dbt_columns(table, search_dirs)
    if columns is None:
        return None
    out: dict[str, bool | None] = {}
    for col in columns:
        tag = ((col.get("config") or {}).get("meta") or {}).get("contains_pii")
        out[col["name"]] = tag if isinstance(tag, bool) else None
    return out


def _resolve_table_from_sql_table(sql_table: str | None) -> str | None:
    """Extract ``<table>`` from ``kipptaf_marts.<table>``; ``None`` otherwise."""
    if not isinstance(sql_table, str):
        return None
    parts = sql_table.split(".", 1)
    if len(parts) != 2 or parts[0] != _EXPECTED_SCHEMA:
        return None
    return parts[1].strip() or None


def _cube_read_marts(cube_dir: Path = _CUBE_MODEL_DIR) -> list[str]:
    """Sorted distinct mart table names from every cube's ``sql_table:``."""
    tables: set[str] = set()
    for path in Path(cube_dir).rglob("*.yml"):
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for cube in doc.get("cubes", []) or []:
            table = _resolve_table_from_sql_table(cube.get("sql_table"))
            if table:
                tables.add(table)
    return sorted(tables)


def _resolve_dbt_column(sql: str | None) -> str | None:
    """Return the dbt column name from a Cube dimension's ``sql:`` value.

    Handles bare column (``col``), ``{CUBE}``-qualified
    (``{CUBE}.col``), and backticked (`col`, ``{CUBE}.`col``).
    Returns ``None`` for SQL expressions or non-string input.
    """
    if not isinstance(sql, str):
        return None
    s = sql.strip()
    if s.startswith("{CUBE}."):
        s = s[len("{CUBE}.") :]
    s = s.strip("`").strip()
    return s if _COLUMN_RE.match(s) else None


def _get_ryaml():
    """Lazy-load ruamel.yaml for round-trip YAML editing.

    ruamel.yaml is declared in PEP 723 script dependencies and is available
    when running via ``uv run``. Tests that import this module via importlib
    only call this lazily, so importing the module never imports ruamel.
    """
    # trunk-ignore-begin(pyright/reportMissingImports): PEP 723 dep
    from ruamel.yaml import YAML
    from ruamel.yaml.scalarstring import FoldedScalarString

    # trunk-ignore-end(pyright/reportMissingImports)

    ry = YAML()
    ry.preserve_quotes = True
    ry.width = 80
    ry.indent(mapping=2, sequence=4, offset=2)
    return ry, FoldedScalarString


# A break point: one space between two non-space characters. Folding the line
# break back to a single space then rebuilds the text exactly, double spaces
# included.
_WRAP_BREAK_RE = re.compile(r"(?<=\S) (?=\S)")


def _wrap(text: str, first_width: int, width: int) -> list[str]:
    """Greedy-wrap ``text`` at ``_WRAP_BREAK_RE`` break points. A word longer
    than the width keeps its own line."""
    lines: list[str] = []
    limit = first_width
    for word in _WRAP_BREAK_RE.split(text):
        if lines and len(lines[-1]) + 1 + len(word) <= limit:
            lines[-1] += " " + word
        else:
            if lines:
                limit = width
            lines.append(word)
    return lines


def _foldable(text: str) -> bool:
    """Whether a ``>-`` block can hold ``text`` exactly: printable characters,
    no paragraph with edge spaces (it would read as more-indented), and no
    leading or trailing line break."""
    paragraphs = text.split("\n")
    return (
        bool(paragraphs[0])
        and bool(paragraphs[-1])
        and all(ch == "\n" or ch.isprintable() for ch in text)
        and all(p == p.strip(" ") for p in paragraphs)
    )


def _double_quote_escape(text: str) -> str:
    """Escape ``text`` for a YAML double-quoted scalar."""
    out: list[str] = []
    for ch in text:
        if ch in '\\"':
            out.append("\\" + ch)
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ch.isprintable():
            out.append(ch)
        elif ord(ch) < 0x100:
            out.append(f"\\x{ord(ch):02x}")
        elif ord(ch) < 0x10000:
            out.append(f"\\u{ord(ch):04x}")
        else:
            out.append(f"\\U{ord(ch):08x}")
    return "".join(out)


def _description_edit(
    lines: list[str], member, text: str
) -> tuple[int, int, list[str]]:
    """Return a ``(start, stop, new_lines)`` slice edit that inserts
    ``description:`` right after the member's ``name:`` line.

    Edits text rather than re-dumping YAML, for the reason ``_tag_edit`` gives.
    Short single-line text is rendered by ruamel, which picks the quoting.
    Longer text is wrapped here to end by column 80 (ruamel overruns its width
    by a word): a ``>-`` block, one blank line per line break, when
    ``_foldable`` allows it, else an escaped double-quoted scalar.
    """
    _require_block(member)
    if "name" not in member:
        raise ValueError(f"member without name: {dict(member)}")
    line, col = member.lc.key("name")
    width = max(80 - col - 2, 40)
    if "\n" not in text and len(text) <= 80:
        ry, _ = _get_ryaml()
        ry.width = 1 << 20
        buf = io.StringIO()
        ry.dump({"description": text}, buf)
        body = buf.getvalue().splitlines(keepends=True)
    elif _foldable(text):
        body = ["description: >-\n"]
        for i, paragraph in enumerate(text.split("\n")):
            if i:
                body.append("\n")
            if paragraph:
                body += [f"  {ln}\n" for ln in _wrap(paragraph, width, width)]
    else:
        opener = 'description: "'
        # One column on every line is kept for the closing quote.
        wrapped = _wrap(
            _double_quote_escape(text),
            max(80 - col - len(opener) - 1, 40),
            width - 1,
        )
        wrapped[-1] += '"'
        body = [opener + wrapped[0] + "\n"] + [f"  {ln}\n" for ln in wrapped[1:]]
    new = [ln if ln == "\n" else " " * col + ln for ln in body]
    if not lines[line].endswith("\n"):
        new[0] = "\n" + new[0]
    return line + 1, line + 1, new


def _patch_cube_file(
    path: Path,
    *,
    search_dirs: tuple[Path, ...] | list[Path] = _DBT_MART_DIRS,
    write: bool = True,
) -> dict[str, int]:
    """Patch dimensions in a single cube file. Return per-action counts.

    With ``write=False`` the counts are the same but the file is untouched.
    """
    counts = {
        "updated": 0,
        "skipped_already": 0,
        "skipped_expr": 0,
        "skipped_no_match": 0,
        "skipped_wrong_schema": 0,
        "skipped_no_dbt_yaml": 0,
    }
    ry, _ = _get_ryaml()
    text = path.read_text(encoding="utf-8")
    doc = ry.load(text) or {}
    lines = text.splitlines(keepends=True)
    edits = []
    cubes = doc.get("cubes") or []
    if not cubes:
        return counts
    if len(cubes) != 1:
        raise ValueError(f"{path}: expected exactly one cube, found {len(cubes)}")
    cube = cubes[0]
    table = _resolve_table_from_sql_table(cube.get("sql_table"))
    if table is None:
        # Also covers a missing ``sql_table:`` key — _resolve_table_from_sql_table
        # returns None for non-string input.
        counts["skipped_wrong_schema"] += 1
        return counts
    descriptions = _load_dbt_descriptions(table, search_dirs=search_dirs)
    if descriptions is None:
        counts["skipped_no_dbt_yaml"] += 1
        return counts
    for dim in cube.get("dimensions") or []:
        if "description" in dim:
            counts["skipped_already"] += 1
            continue
        col = _resolve_dbt_column(dim.get("sql"))
        if col is None:
            counts["skipped_expr"] += 1
            continue
        desc = descriptions.get(col)
        if not desc:
            counts["skipped_no_match"] += 1
            continue
        edits.append(_description_edit(lines, dim, desc))
        counts["updated"] += 1
    if edits and write:
        _apply_edits(path, lines, edits)
    return counts


def _expression_refs(
    sql: str, cube_name: str, columns: set[str]
) -> tuple[set[str], set[tuple[str, str]]]:
    """Return ``(dbt columns read, member references)`` for an expression.

    Columns come from ``{CUBE}.col`` and from bare identifiers found in
    ``columns``, matched
    case-insensitively. Member references are ``{cube.member}`` and
    ``{member}``, the latter as ``(cube_name, member)``. String literals are
    ignored. Any brace left after both substitutions (a Jinja call, a
    three-part path), a qualified name (``other_table.col``), or a ``SELECT``
    or ``FROM`` keyword is returned as a member reference of cube ``"?"``,
    which never resolves: each reads something outside the cube's mart.
    """
    canonical = {c.lower(): c for c in columns}
    found: list[str] = _CUBE_COLUMN_RE.findall(sql)
    cols = {canonical.get(c.lower(), c) for c in found}
    rest = _CUBE_COLUMN_RE.sub(" ", sql)
    members: set[tuple[str, str]] = set()
    for owner, member in _MEMBER_REF_RE.findall(rest):
        if owner == "" and member == "CUBE":
            continue
        members.add((cube_name if owner in ("", "CUBE") else owner, member))
    rest = _MEMBER_REF_RE.sub(" ", rest)
    rest = _STRING_LITERAL_RE.sub(" ", rest)
    if "{" in rest or "}" in rest:
        members.add(("?", rest.strip()))
    members |= {("?", m.group(0)) for m in _FOREIGN_READ_RE.finditer(rest)}
    cols |= {
        canonical[ident.lower()]
        for ident in _IDENTIFIER_RE.findall(rest)
        if ident.lower() in canonical
    }
    return cols, members


def _member_owner(
    cubes: dict[str, dict], cube_name: str, member: str
) -> tuple[str, str] | None:
    """Find the cube that defines ``member``, following ``extends:`` upward."""
    seen: set[str] = set()
    current: str | None = cube_name
    while current is not None and current not in seen and current in cubes:
        seen.add(current)
        cube = cubes[current]
        names = {
            m["name"]
            for m in (cube.get("dimensions") or []) + (cube.get("measures") or [])
        }
        if member in names:
            return current, member
        current = cube.get("extends")
    return None


def _cube_table(cubes: dict[str, dict], cube_name: str) -> str | None:
    """The mart a cube reads: its own ``sql_table:``, else the nearest
    ``extends:`` ancestor's. A cube with its own ``sql:`` reads no mart."""
    seen: set[str] = set()
    current: str | None = cube_name
    while current is not None and current not in seen and current in cubes:
        seen.add(current)
        cube = cubes[current]
        if "sql_table" in cube or "sql" in cube:
            return _resolve_table_from_sql_table(cube.get("sql_table"))
        current = cube.get("extends")
    return None


def _column_tag(
    cube_name: str,
    member: dict,
    col: str,
    table: str | None,
    dbt_tags: dict[str, bool | None] | None,
) -> bool:
    """The dbt tag of ``col``; raise ``UntaggedColumnError`` when it has none."""
    tag = (dbt_tags or {}).get(col)
    if tag is None:
        raise UntaggedColumnError(
            f"{cube_name}.{member['name']}: dbt column {col} on "
            f"{table} has no contains_pii tag"
        )
    return tag


def _resolve_tags(
    cubes: dict[str, dict],
    search_dirs: tuple[Path, ...] | list[Path] = _DBT_MART_DIRS,
) -> dict[str, dict[str, bool | None]]:
    """Map cube name -> member name -> ``contains_pii`` for dimensions and
    measures.

    A cube reads the mart of its own ``sql_table:``, else its ``extends:``
    parent's. A dimension that reads a dbt column directly takes that column's
    tag and raises ``UntaggedColumnError`` when the column has none. An
    aggregate measure is ``False``. A ``min`` or ``max`` measure returns a row
    value, so it is tagged like an expression dimension; any other measure
    keeps its hand tag, else ``None``.

    An expression is ``True`` if any column or member it reads is ``True`` or
    its hand tag is ``True``, and ``False`` if every reference resolves to
    ``False`` and it has no hand ``True``. A hand ``False`` is overwritten by a
    derived ``True``. If a reference cannot be resolved, a hand ``True`` stands;
    anything else raises ``UnresolvedExpressionError``. An expression that
    reads nothing keeps its hand tag, else ``None``. Member references follow
    ``extends:``. A cube whose mart has no dbt YAML raises
    ``MissingMartYamlError``; a reference cycle raises ``ValueError``.
    """
    out: dict[str, dict[str, bool | None]] = {}
    pending: dict[tuple[str, str], tuple[dict, set[tuple[str, str]]]] = {}
    for cube_name, cube in cubes.items():
        table = _cube_table(cubes, cube_name)
        dbt_tags = _load_dbt_pii_tags(table, search_dirs=search_dirs) if table else None
        if table and dbt_tags is None:
            raise MissingMartYamlError(
                f"{cube_name}: no dbt YAML found for mart {table}"
            )

        tags: dict[str, bool | None] = {}
        expressions: list[dict] = []
        for dim in cube.get("dimensions") or []:
            col = _resolve_dbt_column(dim.get("sql"))
            if col is not None and dbt_tags is not None:
                tags[dim["name"]] = _column_tag(cube_name, dim, col, table, dbt_tags)
            else:
                expressions.append(dim)
        for measure in cube.get("measures") or []:
            kind = measure.get("type")
            if kind in AGGREGATE_MEASURE_TYPES:
                tags[measure["name"]] = False
            elif kind in VALUE_MEASURE_TYPES:
                expressions.append(measure)
            else:
                tags[measure["name"]] = _hand_tag(measure)
        for member in expressions:
            sql = member.get("sql")
            cols, refs = _expression_refs(
                sql if isinstance(sql, str) else "", cube_name, set(dbt_tags or {})
            )
            col_tags = [
                _column_tag(cube_name, member, c, table, dbt_tags) for c in sorted(cols)
            ]
            tags[member["name"]] = _hand_tag(member)
            if col_tags or refs:
                pending[(cube_name, member["name"])] = (
                    {"col_tags": col_tags, "hand": _hand_tag(member)},
                    refs,
                )
        out[cube_name] = tags

    while pending:
        progressed = False
        for key, (info, refs) in list(pending.items()):
            values: list[bool] = list(info["col_tags"])
            unresolved: list[str] = []
            waiting = False
            for ref_cube, ref_member in refs:
                owner = _member_owner(cubes, ref_cube, ref_member)
                if owner is None:
                    unresolved.append(f"{ref_cube}.{ref_member}")
                elif owner in pending:
                    waiting = True
                else:
                    tag = out[owner[0]][owner[1]]
                    if tag is None:
                        unresolved.append(f"{owner[0]}.{owner[1]}")
                    else:
                        values.append(tag)
            if any(v is True for v in values):
                result: bool | None = True
            elif waiting:
                continue
            elif unresolved:
                if info["hand"] is not True:
                    raise UnresolvedExpressionError(
                        f"{key[0]}.{key[1]}: cannot derive contains_pii; "
                        f"unresolved references: {', '.join(unresolved)}"
                    )
                result = True
            else:
                result = info["hand"] is True
            out[key[0]][key[1]] = result
            del pending[key]
            progressed = True
        if not progressed:
            names = ", ".join(f"{c}.{m}" for c, m in sorted(pending))
            raise ValueError(f"contains_pii reference cycle among: {names}")
    return out


def _hand_tag(member: dict) -> bool | None:
    """The member's own ``meta.contains_pii`` when it is a ``bool``."""
    tag = (member.get("meta") or {}).get("contains_pii")
    return tag if isinstance(tag, bool) else None


_TAG_VALUE_RE = re.compile(r"contains_pii:[ \t]*[^ \t#\r\n]*")


def _require_block(member) -> None:
    """Raise unless ``member`` is a block mapping; a line edit after a
    flow-style ``{name: x, sql: y}`` member would break the YAML."""
    if not hasattr(member, "fa") or member.fa.flow_style():
        name = member.get("name") if isinstance(member, dict) else member
        raise ValueError(
            f"{name}: flow-style member; rewrite it as a block mapping to sync it"
        )


def _tag_edit(
    lines: list[str], member, value: bool
) -> tuple[int, int, list[str]] | None:
    """Return a ``(start, stop, new_lines)`` slice edit that sets the member's
    ``meta.contains_pii`` to ``value``, or ``None`` when it already is.

    Edits text rather than re-dumping YAML, because a ruamel dump re-folds
    descriptions and rewraps ``sql:`` and ``join_path:`` lines. ``member`` is a
    ruamel round-trip mapping loaded from ``lines``; its line info places the
    edit. An existing tag is rewritten on its own line; otherwise
    ``contains_pii`` becomes the first key of an existing ``meta:``, or a new
    ``meta:`` goes after the member's last content line.
    """
    _require_block(member)
    text = f"contains_pii: {'true' if value else 'false'}"
    if "meta" in member:
        meta = member["meta"]
        if not meta or not hasattr(meta, "fa") or meta.fa.flow_style():
            raise ValueError(
                f"{member.get('name')}: meta must be a non-empty block mapping"
            )
        if "contains_pii" in meta:
            if meta["contains_pii"] is value:
                return None
            line, col = meta.lc.key("contains_pii")
            old = lines[line]
            match = _TAG_VALUE_RE.match(old, col)
            if match is None:
                raise ValueError(f"{member.get('name')}: cannot find contains_pii")
            return line, line + 1, [old[:col] + text + old[match.end() :]]
        line, col = meta.lc.line, meta.lc.col
        return line, line, [" " * col + text + "\n"]
    col = member.lc.col
    end = member.lc.line + 1
    for i in range(member.lc.line + 1, len(lines)):
        stripped = lines[i].strip()
        if not stripped:
            continue
        if len(lines[i]) - len(lines[i].lstrip(" ")) < col:
            break
        if not stripped.startswith("#"):
            end = i + 1
    prefix = ""
    if end == len(lines) and not lines[-1].endswith("\n"):
        prefix = "\n"
    return end, end, [prefix + " " * col + "meta:\n", " " * (col + 2) + text + "\n"]


def _apply_edits(path: Path, lines: list[str], edits: list) -> None:
    """Apply non-overlapping slice edits bottom-up and write ``path``."""
    for start, stop, new in sorted(edits, key=lambda e: e[0], reverse=True):
        lines[start:stop] = new
    path.write_text("".join(lines), encoding="utf-8")


def _patch_pii(
    cube_dir: Path,
    view_dir: Path,
    search_dirs: tuple[Path, ...] | list[Path] = _DBT_MART_DIRS,
    *,
    write: bool,
) -> list[Path]:
    """Tag every cube member under ``cube_dir`` and every view ``includes``
    override under ``view_dir``; return the files that changed.

    An override takes the tag of the member it re-exposes, found on the last
    ``join_path`` cube and followed through ``extends:``. A write only adds
    ``contains_pii`` and ``meta:`` lines or rewrites an existing tag's value;
    every other byte stays. Files are rewritten only when ``write`` is true.
    """
    ry, _ = _get_ryaml()
    docs: dict[Path, tuple] = {}
    cubes: dict[str, dict] = {}
    for path in sorted(Path(cube_dir).rglob("*.yml")):
        text = path.read_text(encoding="utf-8")
        doc = ry.load(text)
        docs[path] = (doc, text.splitlines(keepends=True))
        for cube in (doc or {}).get("cubes") or []:
            cubes[cube["name"]] = cube
    tags = _resolve_tags(cubes, search_dirs)
    changed: list[Path] = []
    for path, (doc, lines) in docs.items():
        edits = []
        for cube in (doc or {}).get("cubes") or []:
            cube_tags = tags[cube["name"]]
            for member in (cube.get("dimensions") or []) + (cube.get("measures") or []):
                tag = cube_tags.get(member["name"])
                edit = _tag_edit(lines, member, tag) if tag is not None else None
                if edit is not None:
                    edits.append(edit)
        if edits:
            changed.append(path)
            if write:
                _apply_edits(path, lines, edits)
    for path in sorted(Path(view_dir).rglob("*.yml")):
        text = path.read_text(encoding="utf-8")
        doc = ry.load(text)
        lines = text.splitlines(keepends=True)
        edits = []
        for view in (doc or {}).get("views") or []:
            for entry in view.get("cubes") or []:
                source = str(entry.get("join_path") or "").split(".")[-1].strip()
                includes = entry.get("includes")
                if not isinstance(includes, list):
                    continue
                for include in includes:
                    if not isinstance(include, dict) or not include.get("meta"):
                        continue
                    owner = _member_owner(cubes, source, include["name"])
                    if owner is None:
                        raise UnresolvedViewMemberError(
                            f"{view.get('name')}: includes override "
                            f"{include['name']} has meta but is not a member of "
                            f"cube {source!r}"
                        )
                    tag = tags[owner[0]][owner[1]]
                    edit = _tag_edit(lines, include, tag) if tag is not None else None
                    if edit is not None:
                        edits.append(edit)
        if edits:
            changed.append(path)
            if write:
                _apply_edits(path, lines, edits)
    return changed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit non-zero if any file would change.",
    )
    args = parser.parse_args(argv)
    write = not args.check
    files = sorted(_CUBE_MODEL_DIR.rglob("*.yml"))
    total: dict[str, int] = {
        "updated": 0,
        "skipped_already": 0,
        "skipped_expr": 0,
        "skipped_no_match": 0,
        "skipped_wrong_schema": 0,
        "skipped_no_dbt_yaml": 0,
    }
    any_changes = False
    any_errors = False
    for f in files:
        try:
            counts = _patch_cube_file(f, search_dirs=_DBT_MART_DIRS, write=write)
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            any_errors = True
            continue
        if counts["updated"]:
            any_changes = True
            print(f"{f}: {counts['updated']} updated")
        for k, v in counts.items():
            total[k] += v
    print(f"\nTotal: {total}")
    try:
        pii_changed = _patch_pii(
            _CUBE_MODEL_DIR, _CUBE_VIEW_DIR, _DBT_MART_DIRS, write=write
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    for f in pii_changed:
        print(f"{f}: contains_pii updated")
    any_changes = any_changes or bool(pii_changed)
    if any_errors:
        return 1
    if args.check and any_changes:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
