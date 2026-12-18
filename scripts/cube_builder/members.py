"""Cube's measures and dimensions, for the builder.

Listing them first keeps the builder from adding a member Cube already has,
under the same name or another: `same_sql` groups measures whose SQL is the
same under different names.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass

from ._cube import Cube, CubeError

# A fact table in any `<prefix>kipptaf_marts` dataset: prod's or a dev build's.
_FACT_TABLE = re.compile(r"\w*kipptaf_marts`?\.`?(fct_\w+)", re.IGNORECASE)


class BuilderCube(Cube):
    """cube-match's Cube client, plus the raw `/meta` the builder lists from."""

    def meta(self) -> dict:
        """Return Cube's `/meta` answer: every cube and view with its members."""
        return self._call("GET", "/meta")


_OPEN = re.compile(r"(?i:rb|br|r|b)?('''|\"\"\"|'|\"|`)")


def _span_end(sql: str, start: int, quote: str, raw: bool) -> int:
    """Return the index just past the quoted span whose body starts at `start`."""
    i, n = start, len(sql)
    while i < n:
        if sql[i] == "\\" and (quote == "`" or not raw):
            i += 2
        elif sql.startswith(quote, i):
            return i + len(quote)
        else:
            i += 1
    return n


def _normalize(sql: str) -> str:
    """Drop comments, collapse whitespace, lower-case outside quoted spans.

    Quoted strings (single, double, triple, raw) and backtick identifiers are
    kept byte-for-byte, with backslash escapes honored.
    """
    out: list[str] = []
    gap = False
    i, n = 0, len(sql)

    def emit(text: str) -> None:
        nonlocal gap
        if gap and out:
            out.append(" ")
        gap = False
        out.append(text)

    while i < n:
        prev_is_word = i > 0 and (sql[i - 1].isalnum() or sql[i - 1] == "_")
        m = None if prev_is_word else _OPEN.match(sql, i)
        if m:
            quote = m.group(1)
            prefix = m.group(0)[: -len(quote)]
            end = _span_end(sql, m.end(), quote, "r" in prefix.lower())
            emit(prefix.lower() + sql[m.end() - len(quote) : end])
            i = end
        elif sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j == -1 else j
            gap = True
        elif sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            i = n if j == -1 else j + 2
            gap = True
        elif sql[i].isspace():
            gap = True
            i += 1
        else:
            emit(sql[i].lower())
            i += 1
    return "".join(out)


def _sql_fingerprint(sql: str) -> str:
    """Hash SQL so cosmetic edits do not change it.

    Args:
        sql: A query.

    Returns:
        The sha256 hex digest of the query with comments removed, whitespace
        collapsed, and everything outside single-quoted literals lower-cased.
    """
    return hashlib.sha256(_normalize(sql).encode()).hexdigest()


def _outer_from(sql: str) -> int:
    """Index of the first `FROM` outside parentheses and quoted text, or -1.

    `EXTRACT(YEAR FROM x)` and `TRIM(BOTH ' ' FROM x)` hold a `FROM` of their
    own that does not start the query's FROM clause.
    """
    depth = 0
    quote = ""
    i = 0

    while i < len(sql):
        ch = sql[i]

        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = ""
        elif ch in "'\"`":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and re.match(r"FROM\b", sql[i:], re.IGNORECASE):
            if i == 0 or not (sql[i - 1].isalnum() or sql[i - 1] == "_"):
                return i

        i += 1

    return -1


def _measure_expression(sql: str, view: str, measure: str) -> str:
    """The SELECT expression of a measure-only compiled query, alias dropped."""
    end = _outer_from(sql)
    head = sql if end < 0 else sql[:end]
    head = re.sub(r"^\s*SELECT\s+", "", head, flags=re.IGNORECASE)
    return head.replace(f"`{view}__{measure}`", "").strip()


@dataclass(frozen=True)
class Member:
    """One measure or dimension; `kind` is `measure` or `dimension`. `view` is
    True when the member belongs to a Cube view rather than a cube. `sql` is a
    measure's compiled expression, `fact` the `fct_*` table it reads ("" when
    none; both "" for a dimension)."""

    name: str
    cube: str
    kind: str
    title: str
    description: str
    sql: str
    sql_fingerprint: str
    fact: str
    view: bool = False


def members(cube: BuilderCube, skipped: list[dict] | None = None) -> list[Member]:
    """Every measure and dimension of every cube and view in `/meta`.

    Each measure is compiled alone; a dimension is listed as `/meta` gives it,
    with no SQL. Compiling asks Cube for SQL and runs nothing in BigQuery. A measure Cube
    cannot compile or bind is left out and, when `skipped` is given, appended
    to it as `{"name", "reason"}`, so one bad measure does not end the listing.
    """
    found = []

    for entry in cube.meta()["cubes"]:
        for dim in entry.get("dimensions", []):
            found.append(
                Member(
                    name=dim["name"],
                    cube=entry["name"],
                    kind="dimension",
                    view=entry.get("type") == "view",
                    title=dim.get("title", ""),
                    description=dim.get("description", ""),
                    sql="",
                    sql_fingerprint="",
                    fact="",
                )
            )

        for measure in entry.get("measures", []):
            name = measure["name"]
            owner, short = name.split(".", 1)

            try:
                compiled = cube.compile({"measures": [name]})
                sql = _measure_expression(compiled.sql, owner, short)
            except (CubeError, KeyError, TypeError) as exc:
                # A reply with no SQL (an error nested under `sql`) skips the measure.
                exc = (
                    exc
                    if isinstance(exc, CubeError)
                    else CubeError(f"no SQL in Cube's reply ({exc!r})")
                )
                if skipped is not None:
                    skipped.append({"name": name, "reason": str(exc)})
                continue

            facts = _FACT_TABLE.findall(compiled.sql)
            found.append(
                Member(
                    name=name,
                    cube=entry["name"],
                    kind="measure",
                    view=entry.get("type") == "view",
                    title=measure.get("title", ""),
                    description=measure.get("description", ""),
                    sql=sql,
                    sql_fingerprint=_sql_fingerprint(sql),
                    fact=facts[0] if facts else "",
                )
            )

    return found


def same_sql(found: list[Member]) -> list[list[Member]]:
    """Groups of measures with equal SQL over the same fact and different names.

    The expression alone is not enough: `count(distinct t.student_id)` on 2
    facts counts different students. Views are included because Cube's `/meta`
    shows a normal viewer only views, but one measure exposed on several views
    shares a short name (the part after the last dot) and is one measure, not a
    duplicate. A dimension has no SQL to compare.
    """
    by_sql = defaultdict(list)

    for m in found:
        if m.sql_fingerprint:
            by_sql[(m.fact, m.sql_fingerprint)].append(m)

    return [
        group
        for group in by_sql.values()
        if len({m.name.rsplit(".", 1)[-1] for m in group}) > 1
    ]
