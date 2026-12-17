"""A run: check one dashboard in budgeted steps, ending in a result either way.

Steps, in order:

0. formulas still current (workbook date, Cube member text);
1. default cells of every sheet, plus the cells Cube serves;
2. every value of every mapped filter, one filter at a time;
3. sampled filter combinations;
4. rules: students behind each difference, and the rules covering them;
5. clusters of what is left;
6. drill: students behind one cell per cluster, and matching cells.

Steps 1 and 2 always finish. After them, a step starts only while the budget
lasts, and `steps_reached` says how far the run got. A problem with one sheet
becomes a "not checked" line, never an exception.
"""

from __future__ import annotations

import dataclasses
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from . import clusters as clusters_mod
from . import compare, freshness, rules, sample
from .compare import Cell
from .cube import CubeError
from .dashfile import Dashboard, Formula, Sheet
from .warehouse import run_settled


@dataclass
class RunResult:
    """Everything a run found. Cell keys and students stay in memory only."""

    dashboard: str
    target: str
    started: str
    seconds: float = 0.0
    bytes_billed: int = 0
    to_reconfirm: list[Formula] = field(default_factory=list)
    default: dict[str, dict[str, int]] = field(default_factory=dict)
    filters: dict[str, dict[str, int]] = field(default_factory=dict)
    cube_gaps: dict[str, list[str]] = field(default_factory=dict)
    served: list[freshness.Served] = field(default_factory=list)
    combos_checked: int = 0
    combos_redrawn: int = 0
    combos_differing: int = 0
    exhaustive: bool = False
    rules: list[rules.RuleResult] = field(default_factory=list)
    unexplained: dict[str, int] = field(default_factory=dict)
    clusters: list[dict] = field(default_factory=list)
    matching_checked: int = 0
    matching_hidden: int = 0
    not_checked: list[tuple[str, str]] = field(default_factory=list)
    confidence_line: str = ""
    steps_reached: int = 0


class _Ctx:
    def __init__(self, d, cube, wh, r):
        self.d, self.cube, self.wh, self.r = d, cube, wh, r
        self.cells: dict[str, list[Cell]] = {}
        self.diffs: dict[str, list[rules.StudentDiff]] = {}
        self.rule_students: dict[str, set[str]] = {}
        self.domains: dict[str, dict[str, list]] = {}

    def query(self, sql: str):
        out = run_settled(self.wh, sql)
        self.r.bytes_billed += out.bytes_billed
        return out

    def raw_member(self, query: dict) -> str | None:
        member = (query.get("measures") or query.get("dimensions") or [""])[0]
        return self.d.raw_members.get(member.split(".")[0])

    def compile(self, query: dict) -> str:
        compiled = self.cube.compile(query, raw_member=self.raw_member(query))
        if compiled.rollups:
            raise CubeError("not checked: Cube used a rollup the check cannot avoid")
        return compiled.sql

    def compare(self, sheet: Sheet, values=None, group_by=()) -> list[Cell]:
        cols = compare.cube_columns(sheet, group_by=group_by)
        cube_sql = self.compile(
            compare.cube_query(sheet, values=values, group_by=group_by)
        )
        where = compare.dash_where(sheet, values or {})
        sql = compare.cell_sql(sheet, cube_sql, cols, where=where, group_by=group_by)
        return compare.cells(self.query(sql), [k for k in cols if k != "value"])

    def student_diffs(self, sheet: Sheet, values=None) -> list[rules.StudentDiff]:
        if not sheet.rows_sql:
            return []
        query = compare.cube_query(
            dataclasses.replace(sheet, cube_query=sheet.cube_rows_query), values=values
        )
        query.pop("measures", None)
        cube_sql = self.compile(query)
        where = compare.dash_where(sheet, values or {})
        rows = self.query(rules.rows_diff_sql(sheet, cube_sql, where=where)).rows
        return rules.diffs_from(rows, sheet.keys)

    def students_of(self, rule) -> set[str]:
        if rule.id not in self.rule_students:
            rows = self.query(rule.students).rows
            self.rule_students[rule.id] = {str(r["student"]) for r in rows}
        return self.rule_students[rule.id]

    def explain(
        self, sheet: Sheet, found: list[Cell], diffs
    ) -> tuple[list[Cell], list]:
        applicable = [r for r in self.d.rules if sheet.name in r.sheets]
        students = {r.id: self.students_of(r) for r in applicable}
        off = [c for c in found if c.status != "match"]
        return rules.explain(sheet, off, diffs, self.d.rules, students)


def _live(d: Dashboard) -> list[Sheet]:
    return [s for s in d.sheets if not s.skip]


def _safely(ctx: _Ctx, sheet: Sheet, fn: Callable[[], None]) -> None:
    try:
        fn()
    except Exception as exc:  # noqa: BLE001 - every problem becomes a report line
        ctx.r.not_checked.append((sheet.name, str(exc)))


def run(
    d: Dashboard,
    cube,
    wh,
    published: datetime | None,
    target: str,
    budget_s: int = 900,
    clock: Callable[[], float] = time.monotonic,
    seed: int | None = None,
) -> RunResult:
    """Check one dashboard; see the module docstring for the steps.

    Args:
        d: The dashboard file.
        cube: A `Cube` client (production, or a local Cube for a branch).
        wh: A `Warehouse`.
        published: The workbook's last-published time, from Tableau; None when
            Tableau could not be read, which the report names.
        target: `production` or the branch name, for the report.
        budget_s: Seconds the run may take; steps 1 and 2 ignore it.
        clock: Seconds, monotonic; replaced in tests.
        seed: Fixes the sample, for a rerun of the same draw.
    """
    start = clock()
    r = RunResult(d.key, target, datetime.now(UTC).isoformat(timespec="seconds"))
    ctx = _Ctx(d, cube, wh, r)
    over = lambda: clock() - start > budget_s  # noqa: E731

    # 0. Formulas still current.
    try:
        kinds = {m: v["kind"] for m, v in cube.members().items()}
        wanted = {
            m for s in d.sheets for f in s.formulas for m in f.member_fingerprints
        }
        fingerprints = {}
        for m in wanted:
            if m in kinds:
                fingerprints[m] = cube.member_fingerprint(m, kinds[m])
        r.to_reconfirm = freshness.to_reconfirm(d, published, fingerprints)
        if published is None:
            r.not_checked.append(("formulas", "Tableau error: workbook date not read"))
    except Exception as exc:  # noqa: BLE001
        r.not_checked.append(("formulas", str(exc)))

    # 1. Default cells, and what Cube serves.
    for sheet in _live(d):

        def default(sheet=sheet):
            found = ctx.compare(sheet)
            ctx.cells[sheet.name] = found
            r.default[sheet.name] = compare.summary(found)
            loaded = cube.load(sheet.cube_query)
            cube_sql = ctx.compile(sheet.cube_query)
            stamps = wh.modified(wh.tables_in(cube_sql)).values()
            fact_modified = max(stamps, default=datetime.now(UTC))
            r.served.append(
                freshness.served(
                    sheet, found, loaded.rows, loaded.last_refresh, fact_modified
                )
            )

        _safely(ctx, sheet, default)
    r.steps_reached = 1

    # 2. Every value of every mapped filter, once per measure and filter column.
    seen: set[tuple[str, str]] = set()
    for sheet in _live(d):
        r.filters[sheet.name] = {}
        r.cube_gaps[sheet.name] = [f.caption for f in sheet.filters if not f.member]
        for f in sheet.filters:
            if not (f.member and f.column):
                continue
            mark = (sheet.cube_query["measures"][0], f.column)

            def each(sheet=sheet, f=f, mark=mark):
                found = ctx.compare(sheet, group_by=[f])
                values = sorted({c.key[-1] for c in found if c.key[-1] is not None})
                ctx.domains.setdefault(sheet.name, {})[f.caption] = values
                if mark not in seen:
                    r.filters[sheet.name][f.caption] = sum(
                        c.status != "match" for c in found
                    )
                    seen.add(mark)

            _safely(ctx, sheet, each)
    r.steps_reached = 2

    rng = random.Random(seed)
    steps = [_combos, _rules, _clusters, _drill_matching]
    for number, step in enumerate(steps, start=3):
        if over():
            break
        step(ctx, rng, seed)
        r.steps_reached = number
    if r.steps_reached == len(steps) + 2:
        # Step 7 is the report itself: every step ran.
        r.steps_reached = 7

    r.confidence_line = sample.confidence_line(
        r.combos_checked, r.combos_differing, exhaustive=r.exhaustive
    )
    r.seconds = round(clock() - start, 1)
    return r


def _combos(ctx: _Ctx, rng: random.Random, seed: int | None) -> None:
    r, sheets = ctx.r, _live(ctx.d)
    r.exhaustive = sample.possible(sheets, ctx.domains) <= 60
    by_name = {s.name: s for s in sheets}
    for combo in sample.draw(sheets, ctx.domains, seed=seed):
        sheet = by_name[combo.sheet]

        def check(combo=combo, sheet=sheet):
            values = {k: [v] for k, v in combo.values.items()}
            if sheet.rows_sql:
                where = compare.dash_where(sheet, values)
                rows_sql = sheet.rows_sql.replace("{where}", f"({where})")
                n = ctx.query(
                    f"SELECT COUNT(DISTINCT {sheet.student_column}) AS n FROM ({rows_sql})"
                ).rows[0]["n"]
                if sample.redraw(combo, n, sheets, ctx.domains, rng) is not None:
                    r.combos_redrawn += 1
                    return
            found = ctx.compare(sheet, values=values)
            r.combos_checked += 1
            if any(c.status != "match" for c in found):
                left, _ = ctx.explain(sheet, found, ctx.student_diffs(sheet, values))
                if left:
                    r.combos_differing += 1

        _safely(ctx, sheet, check)


def _rules(ctx: _Ctx, rng: random.Random, seed: int | None) -> None:
    totals: dict[str, rules.RuleResult] = {}
    for sheet in _live(ctx.d):
        found = ctx.cells.get(sheet.name)
        if found is None:
            continue

        def explain(sheet=sheet, found=found):
            diffs = ctx.student_diffs(sheet)
            ctx.diffs[sheet.name] = diffs
            left, results = ctx.explain(sheet, found, diffs)
            ctx.r.unexplained[sheet.name] = len(left)
            for res in results:
                prior = totals.get(res.rule)
                if prior is None or res.students > prior.students:
                    totals[res.rule] = res

        _safely(ctx, sheet, explain)
    ctx.r.rules = list(totals.values())


def _clusters(ctx: _Ctx, rng: random.Random, seed: int | None) -> None:
    for sheet in _live(ctx.d):
        found = ctx.cells.get(sheet.name)
        if not found or not ctx.r.unexplained.get(sheet.name):
            continue
        diffs = ctx.diffs.get(sheet.name, [])
        left, _ = ctx.explain(sheet, found, diffs)
        still = {id(c) for c in left}
        marked = [
            c
            if c.status == "match" or id(c) in still
            else dataclasses.replace(c, status="match")
            for c in found
        ]
        for cluster in clusters_mod.group(sheet, marked):
            ctx.r.clusters.append(
                {
                    "sheet": sheet.name,
                    "label": cluster.label,
                    "cells": len(cluster.cells),
                    "drill": clusters_mod.drill(cluster, diffs, seed=seed),
                }
            )


def _drill_matching(ctx: _Ctx, rng: random.Random, seed: int | None) -> None:
    pool = []
    for sheet in _live(ctx.d):
        for c in clusters_mod.matching_sample(ctx.cells.get(sheet.name, []), seed=seed):
            pool.append((sheet.name, c))
    picked = random.Random(seed).sample(
        pool, min(clusters_mod.MATCHING_SAMPLE, len(pool))
    )
    for name, c in picked:
        keys = {tuple(str(v) for v in d.key) for d in ctx.diffs.get(name, [])}
        ctx.r.matching_checked += 1
        if tuple(str(v) for v in c.key) in keys:
            ctx.r.matching_hidden += 1
