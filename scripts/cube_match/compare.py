"""One query holding both sides of a check, and the cell comparison.

The dashboard's SQL and Cube's compiled SQL run in the same BigQuery query,
which reads every table as of the moment it starts, so both sides see the same
data. Each side is rounded the same way, at the decimals the sheet displays on
its display scale, so a percent sheet compares percent values.

A sheet's SQL is a template with 2 slots:

- `{where}`: an extra predicate (`TRUE` when there is none);
- `{dims}`: extra group-by columns, each with a leading comma (empty when none),
  in both the SELECT list and the GROUP BY.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Literal

import yaml

from .cube import alias
from .dashfile import FilterMap, Sheet
from .warehouse import QueryResult

Status = Literal["match", "differ", "dashboard_only", "cube_only", "zero_vs_blank"]


@dataclass
class Cell:
    """One cell of a sheet, on both sides, rounded for display.

    Attributes:
        key: The cell's dimension values, in key order.
        dashboard: The dashboard's value, or None when blank.
        cube: Cube's value, or None when blank.
        status: How the 2 compare.
        in_dashboard: Whether the dashboard has a row for the cell.
        in_cube: Whether Cube has a row for the cell.
    """

    key: tuple
    dashboard: float | None
    cube: float | None
    status: Status
    in_dashboard: bool = True
    in_cube: bool = True


def _literal(value) -> str:
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def current_academic_year(today: date) -> int:
    """Return the academic year `today` falls in; July 1 starts a year."""
    return today.year if today.month >= 7 else today.year - 1


_DBT_PROJECT = Path(__file__).resolve().parents[2] / "src/dbt/kipptaf/dbt_project.yml"


def dbt_academic_year() -> int | None:
    """Return dbt's `current_academic_year` var, the year the marts hold.

    It rolls over by hand after July 1, so it is the safer starting year: the
    July 1 rule can point at a year the marts do not hold yet.
    """
    try:
        data = yaml.safe_load(_DBT_PROJECT.read_text(encoding="utf-8"))
        return int(data["vars"]["current_academic_year"])
    except OSError, KeyError, TypeError, ValueError:
        return None


def effective_values(
    sheet: Sheet,
    overrides: dict[str, list] | None = None,
    testing: str | None = None,
    year_filter: str | None = None,
    today: date | None = None,
) -> dict[str, list]:
    """Return the filter values a check applies: each filter's starting slice,
    minus the filter under test, with any chosen values in place of it.

    A sheet's SQL and Cube query hold only its fixed logic; a filter's starting
    slice lives on its `FilterMap`, so a check can reach every other value.
    With `year_filter` named, that filter starts at the current academic year
    when the file gives it no slice, which keeps one-year pruning.
    """
    values = {
        f.caption: list(f.values)
        for f in sheet.filters
        if f.member and f.column and f.values and not f.exclude and f.caption != testing
    }
    for f in sheet.filters:
        if (
            year_filter
            and f.caption == year_filter
            and f.member
            and f.column
            and not f.values
            and f.caption != testing
        ):
            year = (
                current_academic_year(today)
                if today
                else dbt_academic_year() or current_academic_year(date.today())
            )
            values[f.caption] = [str(year)]
    values.update(overrides or {})
    return values


def effective_exclusions(
    sheet: Sheet, overrides: dict[str, list] | None = None, testing: str | None = None
) -> dict[str, list]:
    """Return the exclusive defaults a check applies: filters saved as "every
    value except these", minus the filter under test and any filter given a
    chosen value."""
    chosen = set(overrides or {})
    return {
        f.caption: list(f.values)
        for f in sheet.filters
        if f.member
        and f.column
        and f.values
        and f.exclude
        and f.caption != testing
        and f.caption not in chosen
    }


def display(value, sheet: Sheet) -> float | None:
    """Round a value for display the way the comparison query does.

    The query casts to NUMERIC before scaling and rounds half away from zero, so
    0.285 on a percent sheet at 0 decimals reads 29 on both sides.
    """
    if value is None:
        return None
    numeric = Decimal(str(value)).quantize(Decimal("1e-9"), rounding=ROUND_HALF_UP)
    scaled = numeric * (100 if sheet.percent else 1)
    quantum = Decimal(1).scaleb(-sheet.decimals)
    return float(scaled.quantize(quantum, rounding=ROUND_HALF_UP))


def year_in_effect(values: dict[str, list], caption: str) -> int | None:
    """Return the single academic year a check is pinned to, if it is pinned."""
    chosen = values.get(caption) or []
    return int(chosen[0]) if len(chosen) == 1 and chosen[0] is not None else None


def prune(sql: str, tables: list[dict], year: int) -> str:
    """Limit each named fact in Cube's SQL to one academic year's partitions.

    Cube filters the academic year through the dates table, which BigQuery
    cannot use to skip a fact's partitions, so every query reads every year. A
    run swaps each reference for a subquery on the fact's own date column,
    July 1 to June 30, only after the sheet's default cells show the swap gives
    identical cells.
    """
    for spec in tables:
        dataset, table = spec["table"].split(".", 1)
        pattern = re.compile(
            rf"(?:`?teamster-332318`?\.)?`?{re.escape(dataset)}`?\.`?{re.escape(table)}`?(?!\w)"
        )
        source = (
            # trunk-ignore(bandit/B608): SQL built from the dashboard file the analyst writes, run read-only
            f"(SELECT * FROM `teamster-332318.{dataset}.{table}` "
            f"WHERE {spec['column']} BETWEEN DATE '{year}-07-01' "
            f"AND DATE '{year + 1}-06-30')"
        )
        sql = pattern.sub(lambda _, s=source: s, sql)
    return sql


def extra_groupings(sheet: Sheet, group_by: Sequence[FilterMap]) -> list[FilterMap]:
    """Return the groupings a check adds: mapped filters not already a sheet key."""
    return [f for f in group_by if f.column and f.member and f.column not in sheet.keys]


def dash_where(
    sheet: Sheet, values: dict[str, list], exclude: dict[str, list] | None = None
) -> str:
    """Return the dashboard-side predicate for chosen filter values.

    Only mapped filters are applied; values compare as text, so a number
    chosen in the workbook matches however the column stores it.
    """
    by_caption = {f.caption: f for f in sheet.filters}
    parts = []
    for caption, chosen in values.items():
        f = by_caption[caption]
        if not f.column or not f.member:
            continue
        keep = [v for v in chosen if v is not None]
        tests = [f"{f.column} IS NULL"] if None in chosen else []
        if keep:
            listed = ", ".join(_literal(v) for v in keep)
            tests.append(f"CAST({f.column} AS STRING) IN ({listed})")
        part = " OR ".join(tests)
        parts.append(f"({part})" if None in chosen else part)
    for caption, dropped in (exclude or {}).items():
        f = by_caption[caption]
        keep = [v for v in dropped if v is not None]
        listed = ", ".join(_literal(v) for v in keep)
        if None in dropped:
            tests = [f"{f.column} IS NOT NULL"]
            if keep:
                tests.append(f"CAST({f.column} AS STRING) NOT IN ({listed})")
            parts.append("(" + " AND ".join(tests) + ")")
        elif keep:
            # Tableau's except list and Cube's notEquals both keep NULL rows.
            parts.append(
                f"({f.column} IS NULL OR CAST({f.column} AS STRING) NOT IN ({listed}))"
            )
    return " AND ".join(parts) or "TRUE"


def cube_query(
    sheet: Sheet,
    values: dict[str, list] | None = None,
    group_by: Sequence[FilterMap] = (),
    exclude: dict[str, list] | None = None,
) -> dict:
    """Return the sheet's Cube query with chosen filter values and extra groupings."""
    query = copy.deepcopy(sheet.cube_query)
    by_caption = {f.caption: f for f in sheet.filters}
    for caption, chosen in (values or {}).items():
        f = by_caption[caption]
        if f.member:
            keep = [str(v) for v in chosen if v is not None]
            equals = {"member": f.member, "operator": "equals", "values": keep}
            blank = {"member": f.member, "operator": "notSet"}
            if None in chosen:
                picked = {"or": [equals, blank]} if keep else blank
            else:
                picked = equals
            query.setdefault("filters", []).append(picked)
    for caption, dropped in (exclude or {}).items():
        f = by_caption[caption]
        keep = [str(v) for v in dropped if v is not None]
        if None in dropped:
            query.setdefault("filters", []).append(
                {"member": f.member, "operator": "set"}
            )
        if keep:
            query.setdefault("filters", []).append(
                {"member": f.member, "operator": "notEquals", "values": keep}
            )
    for f in extra_groupings(sheet, group_by):
        if f.member not in query.setdefault("dimensions", []):
            query["dimensions"].append(f.member)
    return query


def cube_columns(sheet: Sheet, group_by: Sequence[FilterMap] = ()) -> dict[str, str]:
    """Map each dashboard key, extra grouping and `value` to Cube's column names."""
    dims = sheet.cube_query.get("dimensions") or []
    cols = {key: alias(dim) for key, dim in zip(sheet.keys, dims, strict=False)}
    for f in extra_groupings(sheet, group_by):
        if f.column and f.member:
            cols[f.column] = alias(f.member)
    cols["value"] = alias(sheet.cube_query["measures"][0])
    return cols


def fill(sheet: Sheet, where: str = "TRUE", group_by: Sequence[FilterMap] = ()) -> str:
    """Return the sheet's SQL with its `{where}` and `{dims}` slots filled."""
    extra = "".join(f", {f.column}" for f in extra_groupings(sheet, group_by))
    return sheet.sql.replace("{where}", f"({where})").replace("{dims}", extra)


def _key_expr(side: str, col: str) -> str:
    return f"TRIM(CAST({side}.{col} AS STRING))"


def cell_sql(
    sheet: Sheet,
    cube_sql: str,
    columns: dict[str, str],
    where: str = "TRUE",
    group_by: Sequence[FilterMap] = (),
) -> str:
    """Return the one query comparing a sheet's cells on both sides.

    Columns out: each key, `in_dash`, `in_cube`, `dash_value`, `cube_value`.
    Keys join after `TRIM`, so a trailing space never splits a cell; case is
    kept, so a case-only mismatch shows up for the clusters to name.
    """
    keys = [k for k in columns if k != "value"]
    scale = "100" if sheet.percent else "1"
    picked = "".join(f"{columns[k]} AS {k}, " for k in keys)
    joined = (
        " AND ".join(
            f"IFNULL({_key_expr('d', k)}, '') = IFNULL({_key_expr('c', k)}, '')"
            for k in keys
        )
        or "TRUE"
    )
    out_keys = "".join(
        f"COALESCE({_key_expr('d', k)}, {_key_expr('c', k)}) AS {k}, " for k in keys
    )
    return (
        # trunk-ignore(bandit/B608): SQL built from the dashboard file the analyst writes, run read-only
        f"WITH dash AS (SELECT *, TRUE AS __present FROM ({fill(sheet, where, group_by)})),\n"
        f"cube_side AS (SELECT {picked}{columns['value']} AS value, "
        f"TRUE AS __present FROM ({cube_sql}))\n"
        f"SELECT {out_keys}\n"
        f"  d.__present IS NOT NULL AS in_dash, c.__present IS NOT NULL AS in_cube,\n"
        f"  ROUND(CAST(d.value AS NUMERIC) * {scale}, {sheet.decimals}) AS dash_value,\n"
        f"  ROUND(CAST(c.value AS NUMERIC) * {scale}, {sheet.decimals}) AS cube_value\n"
        f"FROM dash AS d FULL OUTER JOIN cube_side AS c ON {joined}"
    )


def _status(in_d: bool, in_c: bool, dv, cv) -> Status:
    if dv is None and cv is None:
        return "match"
    if (dv is None and cv == 0) or (cv is None and dv == 0):
        return "zero_vs_blank"
    if in_d and not in_c:
        return "dashboard_only"
    if in_c and not in_d:
        return "cube_only"
    if dv is None or cv is None:
        return "dashboard_only" if cv is None else "cube_only"
    return "match" if float(dv) == float(cv) else "differ"


def cells(
    result: QueryResult, keys: list[str], zero_is_blank: bool = False
) -> list[Cell]:
    """Turn the comparison query's rows into cells.

    With `zero_is_blank`, a 0 on one side against a blank on the other is a
    match: the sheet shows no mark for a count of 0.
    """
    out = []
    for r in result.rows:
        dv, cv = r["dash_value"], r["cube_value"]
        status = _status(r["in_dash"], r["in_cube"], dv, cv)
        if zero_is_blank and status == "zero_vs_blank":
            status = "match"
        out.append(
            Cell(
                key=tuple(r[k] for k in keys),
                dashboard=None if dv is None else float(dv),
                cube=None if cv is None else float(cv),
                status=status,
                in_dashboard=bool(r["in_dash"]),
                in_cube=bool(r["in_cube"]),
            )
        )
    return out


def summary(found: list[Cell]) -> dict[str, int]:
    """Count cells per status; flag a side with no rows at all."""
    out = {
        s: 0
        for s in ("match", "differ", "dashboard_only", "cube_only", "zero_vs_blank")
    }
    for c in found:
        out[c.status] += 1
    out["no_dashboard_rows"] = int(not any(c.in_dashboard for c in found))
    out["no_cube_rows"] = int(not any(c.in_cube for c in found))
    return out
