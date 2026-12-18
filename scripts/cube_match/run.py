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
    fingerprints: dict[str, str] = field(default_factory=dict)
    default: dict[str, dict[str, int]] = field(default_factory=dict)
    filters: dict[str, dict[str, int]] = field(default_factory=dict)
    cube_gaps: dict[str, list[str]] = field(default_factory=dict)
    served: list[freshness.Served] = field(default_factory=list)
    combos_target: int = 0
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
    skipped: list[tuple[str, str]] = field(default_factory=list)
    no_formulas: list[str] = field(default_factory=list)
    confidence_line: str = ""
    steps_reached: int = 0


class _Ctx:
    def __init__(self, d, cube, wh, r):
        self.d, self.cube, self.wh, self.r = d, cube, wh, r
        self.cells: dict[str, list[Cell]] = {}
        self.diffs: dict[str, list[rules.StudentDiff]] = {}
        self.rule_students: dict[str, set[str]] = {}
        self.domains: dict[str, dict[str, list]] = {}
        # Each rule's largest result across every check that applied it.
        self.rule_totals: dict[str, rules.RuleResult] = {}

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

    def compare(
        self, sheet: Sheet, values=None, group_by=(), testing=None
    ) -> list[Cell]:
        chosen = values
        values = compare.effective_values(sheet, chosen, testing)
        exclude = compare.effective_exclusions(sheet, chosen, testing)
        cols = compare.cube_columns(sheet, group_by=group_by)
        cube_sql = self.compile(
            compare.cube_query(sheet, values=values, group_by=group_by, exclude=exclude)
        )
        where = compare.dash_where(sheet, values, exclude)
        sql = compare.cell_sql(sheet, cube_sql, cols, where=where, group_by=group_by)
        return compare.cells(self.query(sql), [k for k in cols if k != "value"])

    def student_diffs(
        self, sheet: Sheet, values=None, testing=None
    ) -> list[rules.StudentDiff]:
        if not sheet.rows_sql:
            return []
        chosen = values
        values = compare.effective_values(sheet, chosen, testing)
        exclude = compare.effective_exclusions(sheet, chosen, testing)
        query = compare.cube_query(
            dataclasses.replace(sheet, cube_query=sheet.cube_rows_query),
            values=values,
            exclude=exclude,
        )
        query.pop("measures", None)
        cube_sql = self.compile(query)
        where = compare.dash_where(sheet, values, exclude)
        rows = self.query(rules.rows_diff_sql(sheet, cube_sql, where=where)).rows
        return rules.diffs_from(rows, sheet.keys)

    def students_of(self, rule) -> set[str]:
        if rule.id not in self.rule_students:
            rows = self.query(rule.students).rows
            self.rule_students[rule.id] = {str(r["student"]) for r in rows}
        return self.rule_students[rule.id]

    def applicable_students(self, sheet: Sheet) -> dict[str, set[str]]:
        return {
            r.id: self.students_of(r) for r in self.d.rules if sheet.name in r.sheets
        }

    def explain(
        self, sheet: Sheet, found: list[Cell], diffs
    ) -> tuple[list[Cell], list]:
        off = [c for c in found if c.status != "match"]
        left, results = rules.explain(
            sheet, off, diffs, self.d.rules, self.applicable_students(sheet)
        )
        for res in results:
            prior = self.rule_totals.get(res.rule)
            if prior is None or res.students > prior.students:
                self.rule_totals[res.rule] = res
        return left, results

    def filter_unexplained(self, sheet: Sheet, f, found: list[Cell], idx: int) -> int:
        """Count a filter check's differing cells no rule explains, value by value."""
        extra = idx >= len(sheet.keys)
        left_total = 0
        by_value: dict = {}
        for c in found:
            if c.status != "match":
                by_value.setdefault(c.key[idx], []).append(c)
        for value, cells in by_value.items():
            diffs = self.student_diffs(sheet, {f.caption: [value]}, testing=f.caption)
            stripped = [
                dataclasses.replace(c, key=c.key[: len(sheet.keys)]) if extra else c
                for c in cells
            ]
            left, _ = self.explain(sheet, stripped, diffs)
            left_total += len(left)
        return left_total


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
        r.fingerprints = fingerprints
        r.to_reconfirm = freshness.to_reconfirm(d, published, fingerprints)
        if published is None:
            r.not_checked.append(("formulas", "Tableau error: workbook date not read"))
    except Exception as exc:  # noqa: BLE001
        r.not_checked.append(("formulas", str(exc)))

    r.skipped = [(s.name, s.skip) for s in d.sheets if s.skip]
    r.no_formulas = [s.name for s in _live(d) if not s.formulas]

    # 1. Default cells, and what Cube serves.
    for sheet in _live(d):

        def default(sheet=sheet):
            found = ctx.compare(sheet)
            ctx.cells[sheet.name] = found
            r.default[sheet.name] = compare.summary(found)
            loaded = cube.load(sheet.cube_query)
            cube_sql = ctx.compile(sheet.cube_query)
            stamps = wh.modified(wh.tables_in(cube_sql)).values()
            fact_modified = max(stamps, default=None)
            r.served.append(
                freshness.served(
                    sheet, found, loaded.rows, loaded.rollup_refreshed, fact_modified
                )
            )

        _safely(ctx, sheet, default)
    r.steps_reached = 1

    # 2. Every value of every mapped filter, its default dropped, with rules
    # applied to what differs.
    for sheet in _live(d):
        r.filters[sheet.name] = {}
        r.cube_gaps[sheet.name] = [f.caption for f in sheet.filters if not f.member]
        for f in sheet.filters:
            if not (f.member and f.column):
                continue

            def each(sheet=sheet, f=f):
                found = ctx.compare(sheet, group_by=[f], testing=f.caption)
                keys = [
                    *sheet.keys,
                    *[g.column for g in compare.extra_groupings(sheet, [f])],
                ]
                idx = keys.index(f.column)
                values = sorted({c.key[idx] for c in found if c.key[idx] is not None})
                ctx.domains.setdefault(sheet.name, {})[f.caption] = values
                r.filters[sheet.name][f.caption] = ctx.filter_unexplained(
                    sheet, f, found, idx
                )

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
    drawn = sample.draw(sheets, ctx.domains, seed=seed)
    r.combos_target = len(drawn)
    for first in drawn:
        sheet = by_name[first.sheet]

        def check(combo=first, sheet=sheet):
            # A combination on fewer than 10 students is redrawn on the same
            # sheet, a few times at most; one never large enough is not checked.
            for _ in range(5):
                values = {k: [v] for k, v in combo.values.items()}
                if not sheet.rows_sql:
                    break
                applied = compare.effective_values(sheet, values)
                where = compare.dash_where(
                    sheet, applied, compare.effective_exclusions(sheet, values)
                )
                rows_sql = sheet.rows_sql.replace("{where}", f"({where})")
                n = ctx.query(
                    f"SELECT COUNT(DISTINCT {sheet.student_column}) AS n FROM ({rows_sql})"
                ).rows[0]["n"]
                again = sample.redraw(combo, n, sheets, ctx.domains, rng)
                if again is None:
                    break
                r.combos_redrawn += 1
                combo = again
            else:
                return
            found = ctx.compare(sheet, values=values)
            r.combos_checked += 1
            if any(c.status != "match" for c in found):
                left, _ = ctx.explain(sheet, found, ctx.student_diffs(sheet, values))
                if left:
                    r.combos_differing += 1

        _safely(ctx, sheet, check)


def _rules(ctx: _Ctx, rng: random.Random, seed: int | None) -> None:
    for sheet in _live(ctx.d):
        found = ctx.cells.get(sheet.name)
        if found is None:
            continue

        def explain(sheet=sheet, found=found):
            diffs = ctx.student_diffs(sheet)
            ctx.diffs[sheet.name] = diffs
            left, _ = ctx.explain(sheet, found, diffs)
            ctx.r.unexplained[sheet.name] = len(left)

        _safely(ctx, sheet, explain)
    ctx.r.rules = list(ctx.rule_totals.values())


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
    by_name = {s.name: s for s in _live(ctx.d)}
    for name, c in picked:
        covered = set().union(*ctx.applicable_students(by_name[name]).values())
        key = tuple(str(v) for v in c.key)
        hidden = {
            d.student
            for d in ctx.diffs.get(name, [])
            if tuple(str(v) for v in d.key) == key and d.student not in covered
        }
        ctx.r.matching_checked += 1
        if hidden:
            ctx.r.matching_hidden += 1
