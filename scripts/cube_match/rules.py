"""Student-level differences behind a sheet's cells, and the rules that explain them.

A cell is explained when every student behind its difference is covered by a
rule that applies to the sheet. That works the same for counts, rates and
averages, so no rule needs arithmetic on a rate.

A sheet's `rows_sql` returns its keys, its student column, then any per-student
value columns named `value_1`, `value_2`, ... in the order of the Cube rows
query's dimensions after the keys and the student member.
"""

from __future__ import annotations

from dataclasses import dataclass

from .compare import Cell, extra_groupings
from .cube import alias
from .dashfile import Rule, Sheet


@dataclass(frozen=True)
class StudentDiff:
    """One student differing behind one cell. Local only; never written to a file.

    Attributes:
        key: The cell's dimension values, as trimmed text.
        student: The student's identifier, as text.
        kind: `dashboard_only`, `cube_only` or `value_differs`.
    """

    key: tuple
    student: str
    kind: str


@dataclass
class RuleResult:
    """What one rule covered on one sheet.

    Attributes:
        rule: The rule's id.
        students: Differing students the rule covers.
        in_range: Whether that count is inside the rule's expected range.
        cells_explained: Cells the rule helped explain completely.
    """

    rule: str
    students: int
    in_range: bool
    cells_explained: int


def _cube_row_columns(sheet: Sheet, extras=()) -> dict[str, str]:
    dims = sheet.cube_rows_query.get("dimensions") or []
    n = len(sheet.keys)
    cols = {k: alias(d) for k, d in zip(sheet.keys, dims[:n], strict=False)}
    for f in extras:
        cols[f.column] = alias(f.member)
    cols["student"] = alias(sheet.student_member)
    grouped = {f.member for f in extras}
    rest = [d for d in dims[n:] if d != sheet.student_member and d not in grouped]
    for i, d in enumerate(rest, start=1):
        cols[f"value_{i}"] = alias(d)
    return cols


def _t(side: str, col: str) -> str:
    return f"TRIM(CAST({side}.{col} AS STRING))"


def rows_diff_sql(
    sheet: Sheet, cube_rows_sql: str, where: str = "TRUE", group_by=()
) -> str:
    """Return one query listing the students who differ behind each cell.

    Columns out: each key, each extra grouping, `student`, `kind`. Students the
    same on both sides are left out. With `group_by`, the sheet's `rows_sql`
    needs a `{dims}` slot after its student column.
    """
    extras = extra_groupings(sheet, group_by)
    cols = _cube_row_columns(sheet, extras)
    keys = [*sheet.keys, *[f.column for f in extras]]
    values = [c for c in cols if c.startswith("value_")]
    dash_cols = ", ".join(keys + [f"{sheet.student_column} AS student"] + values)
    cube_cols = ", ".join(f"{a} AS {c}" for c, a in cols.items())
    on = " AND ".join(
        f"IFNULL({_t('d', k)}, '') = IFNULL({_t('c', k)}, '')"
        for k in [*keys, "student"]
    )
    differs = (
        " OR ".join(
            f"IFNULL(CAST(d.{v} AS STRING), '') != IFNULL(CAST(c.{v} AS STRING), '')"
            for v in values
        )
        or "FALSE"
    )
    out_keys = ", ".join(
        f"COALESCE({_t('d', k)}, {_t('c', k)}) AS {k}" for k in [*keys, "student"]
    )
    rows = sheet.rows_sql.replace("{where}", f"({where})").replace(
        "{dims}", "".join(f", {f.column}" for f in extras)
    )
    return (
        # trunk-ignore(bandit/B608): SQL built from the dashboard file the analyst writes, run read-only
        f"WITH d AS (SELECT DISTINCT {dash_cols}, TRUE AS __present FROM ({rows})),\n"
        f"c AS (SELECT DISTINCT {cube_cols}, TRUE AS __present FROM ({cube_rows_sql})),\n"
        f"j AS (SELECT {out_keys},\n"
        f"  CASE WHEN d.__present IS NULL THEN 'cube_only'\n"
        f"       WHEN c.__present IS NULL THEN 'dashboard_only'\n"
        f"       WHEN {differs} THEN 'value_differs' END AS kind\n"
        f"  FROM d FULL OUTER JOIN c ON {on})\n"
        f"SELECT * FROM j WHERE kind IS NOT NULL"
    )


def diffs_from(rows: list[dict], keys: list[str]) -> list[StudentDiff]:
    """Turn `rows_diff_sql`'s rows into student differences."""
    return [
        StudentDiff(tuple(r[k] for k in keys), str(r["student"]), r["kind"])
        for r in rows
    ]


def fits(rule: Rule, kind: str) -> bool:
    """Whether a student difference of this kind is on the side the rule names."""
    side = "dashboard_only" if rule.higher == "dashboard" else "cube_only"
    return kind in (side, "value_differs")


def covered(rule: Rule, diffs: list[StudentDiff], rule_students: set[str]) -> set[str]:
    """Return the differing students a rule covers, on the side it names."""
    return {
        d.student for d in diffs if d.student in rule_students and fits(rule, d.kind)
    }


def explain(
    sheet: Sheet,
    differing: list[Cell],
    diffs: list[StudentDiff],
    rules: list[Rule],
    rule_students: dict[str, set[str]],
) -> tuple[list[Cell], list[RuleResult]]:
    """Return the cells still unexplained, and what each applicable rule covered.

    Args:
        sheet: The sheet checked.
        differing: Its cells that do not match.
        diffs: The students differing behind its cells.
        rules: Every rule in the dashboard file.
        rule_students: Each rule's covered students, from its `students` query.
    """
    applicable = [r for r in rules if sheet.name in r.sheets]
    by_cell: dict[tuple, list[StudentDiff]] = {}
    for d in diffs:
        by_cell.setdefault(tuple(str(v) for v in d.key), []).append(d)
    explained_by: dict[str, int] = {r.id: 0 for r in applicable}
    left = []
    for cell in differing:
        cell_diffs = by_cell.get(tuple(str(v) for v in cell.key), [])
        covering = [
            {
                r.id
                for r in applicable
                if covered(r, [d], rule_students.get(r.id, set()))
            }
            for d in cell_diffs
        ]
        if cell_diffs and all(covering):
            for rule_id in set().union(*covering):
                explained_by[rule_id] += 1
        else:
            left.append(cell)
    results = []
    for r in applicable:
        n = len(covered(r, diffs, rule_students.get(r.id, set())))
        results.append(
            RuleResult(r.id, n, r.expected[0] <= n <= r.expected[1], explained_by[r.id])
        )
    return left, results
