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
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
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
    asana_task: str = ""
    cube_host: str = ""
    members: list[str] = field(default_factory=list)
    seconds: float = 0.0
    bytes_billed: int = 0
    to_reconfirm: list[Formula] = field(default_factory=list)
    fingerprints: dict[str, str] = field(default_factory=dict)
    sheet_fingerprints: dict[str, str] = field(default_factory=dict)
    workbook_published: str = ""
    default: dict[str, dict[str, int]] = field(default_factory=dict)
    filters: dict[str, dict[str, int]] = field(default_factory=dict)
    # Per sheet: filters the dashboard offers that Cube has no member for.
    missing_in_cube: dict[str, list[str]] = field(default_factory=dict)
    served: list[freshness.Served] = field(default_factory=list)
    combos_target: int = 0
    combos_checked: int = 0
    combos_small: int = 0
    combos_redrawn: int = 0
    combos_differing: int = 0
    # Per sheet: unexplained differing combinations.
    combos_differing_by_sheet: dict[str, int] = field(default_factory=dict)
    exhaustive: bool = False
    rules: list[rules.RuleResult] = field(default_factory=list)
    unexplained: dict[str, int] = field(default_factory=dict)
    clusters: list[dict] = field(default_factory=list)
    matching_checked: int = 0
    matching_hidden: int = 0
    # Per sheet: matching cells that hide differing students (step 6).
    matching_hidden_by_sheet: dict[str, int] = field(default_factory=dict)
    # Per sheet: rules that covered a differing student in any step.
    rule_hits: dict[str, set[str]] = field(default_factory=dict)
    not_checked: list[tuple[str, str]] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    no_formulas: list[str] = field(default_factory=list)
    pruned: dict[str, bool] = field(default_factory=dict)
    cost_by: dict[str, int] = field(default_factory=dict)
    # Filter values and combinations that differ unexplained, cell by cell.
    # Terminal only: they name schools and other cell keys.
    details: list[dict] = field(default_factory=list)
    confidence_line: str = ""
    steps_reached: int = 0


class _Ctx:
    def __init__(self, d, cube, wh, r, workers=1):
        self.d, self.cube, self.wh, self.r = d, cube, wh, r
        self.workers = workers
        self.lock = threading.Lock()
        self.step = "setup"
        self.cells: dict[str, list[Cell]] = {}
        self.diffs: dict[str, list[rules.StudentDiff]] = {}
        self.rule_students: dict[str, set[str]] = {}
        self.domains: dict[str, dict[str, list]] = {}
        # Each rule's largest result across every check that applied it.
        self.rule_totals: dict[str, rules.RuleResult] = {}

    def query(self, sql: str, students: bool = False):
        out = run_settled(self.wh, sql)
        label = f"{self.step} (students)" if students else self.step
        with self.lock:
            self.r.bytes_billed += out.bytes_billed
            self.r.cost_by[label] = self.r.cost_by.get(label, 0) + out.bytes_billed
        return out

    def parallel(self, items, fn) -> None:
        """Run `fn` over `items` on the worker pool; each call reports its own errors."""
        if self.workers <= 1:
            for item in items:
                fn(item)
            return
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            list(pool.map(fn, items))

    def raw_member(self, query: dict) -> str | None:
        member = (query.get("measures") or query.get("dimensions") or [""])[0]
        return self.d.raw_members.get(member.split(".")[0])

    def compile(self, query: dict) -> str:
        compiled = self.cube.compile(query, raw_member=self.raw_member(query))
        if compiled.rollups:
            raise CubeError("not checked: Cube used a rollup the check cannot avoid")
        return compiled.sql

    def pruned_sql(self, sheet: Sheet, cube_sql: str, values: dict, force=None) -> str:
        use = self.r.pruned.get(sheet.name) if force is None else force
        year = compare.year_in_effect(values, self.d.year_filter)
        if use and year and self.d.prune:
            return compare.prune(cube_sql, self.d.prune, year)
        return cube_sql

    def compare(
        self, sheet: Sheet, values=None, group_by=(), testing=None, force_prune=None
    ) -> list[Cell]:
        chosen = values
        values = compare.effective_values(sheet, chosen, testing, self.d.year_filter)
        exclude = compare.effective_exclusions(sheet, chosen, testing)
        cols = compare.cube_columns(sheet, group_by=group_by)
        cube_sql = self.compile(
            compare.cube_query(sheet, values=values, group_by=group_by, exclude=exclude)
        )
        cube_sql = self.pruned_sql(sheet, cube_sql, values, force_prune)
        where = compare.dash_where(sheet, values, exclude)
        sql = compare.cell_sql(sheet, cube_sql, cols, where=where, group_by=group_by)
        return compare.cells(
            self.query(sql), [k for k in cols if k != "value"], sheet.zero_is_blank
        )

    def student_diffs(
        self, sheet: Sheet, values=None, testing=None, group_by=()
    ) -> list[rules.StudentDiff]:
        if not sheet.rows_sql:
            return []
        chosen = values
        values = compare.effective_values(sheet, chosen, testing, self.d.year_filter)
        exclude = compare.effective_exclusions(sheet, chosen, testing)
        query = compare.cube_query(
            dataclasses.replace(sheet, cube_query=sheet.cube_rows_query),
            values=values,
            exclude=exclude,
            group_by=group_by,
        )
        query.pop("measures", None)
        cube_sql = self.pruned_sql(sheet, self.compile(query), values)
        where = compare.dash_where(sheet, values, exclude)
        rows = self.query(
            rules.rows_diff_sql(sheet, cube_sql, where=where, group_by=group_by),
            students=True,
        ).rows
        keys = [
            *sheet.keys,
            *[f.column for f in compare.extra_groupings(sheet, group_by)],
        ]
        return rules.diffs_from(rows, keys)

    def students_of(self, rule) -> set[str]:
        if rule.id not in self.rule_students:
            rows = self.query(rule.students, students=True).rows
            self.rule_students[rule.id] = {str(r["student"]) for r in rows}
        return self.rule_students[rule.id]

    def applicable_students(self, sheet: Sheet) -> dict[str, set[str]]:
        return {
            r.id: self.students_of(r) for r in self.d.rules if sheet.name in r.sheets
        }

    def explain(
        self, sheet: Sheet, found: list[Cell], diffs, sized: bool = True
    ) -> tuple[list[Cell], list]:
        """Apply the rules to a check's differing cells.

        With `sized` false (a random combination), the rule's size is left
        alone, so its range check gives the same answer on every seed.
        """
        off = [c for c in found if c.status != "match"]
        left, results = rules.explain(
            sheet, off, diffs, self.d.rules, self.applicable_students(sheet)
        )
        hit = {res.rule for res in results if res.students > 0}
        if hit:
            with self.lock:
                self.r.rule_hits.setdefault(sheet.name, set()).update(hit)
        if not sized:
            return left, results
        with self.lock:
            for res in results:
                prior = self.rule_totals.get(res.rule)
                if prior is None or res.students > prior.students:
                    self.rule_totals[res.rule] = res
        return left, results

    def filter_unexplained(self, sheet: Sheet, f, found: list[Cell], idx: int) -> int:
        """Count a filter check's differing cells no rule explains, value by value."""
        extra = idx >= len(sheet.keys)
        left_total = 0
        # A blank group only Cube has is one the dashboard's filter cannot
        # select, so it is not a difference a stakeholder could see.
        off = [
            c
            for c in found
            if c.status != "match"
            and not (c.key[idx] is None and c.status == "cube_only")
        ]
        if off and (not extra or "{dims}" in sheet.rows_sql):
            # One student comparison for the whole filter, its default dropped.
            group = [f] if extra else []
            diffs = self.student_diffs(sheet, testing=f.caption, group_by=group)
            left, _ = self.explain(sheet, off, diffs)
            with self.lock:
                self.r.details += [
                    {
                        "sheet": sheet.name,
                        "where": f"{f.caption} = {c.key[idx]}",
                        "key": c.key[: len(sheet.keys)] if extra else c.key,
                        "dashboard": c.dashboard,
                        "cube": c.cube,
                    }
                    for c in left
                ]
            return len(left)
        by_value: dict = {}
        for c in off:
            by_value.setdefault(c.key[idx], []).append(c)
        for value, cells in by_value.items():
            diffs = self.student_diffs(sheet, {f.caption: [value]}, testing=f.caption)
            stripped = [
                dataclasses.replace(c, key=c.key[: len(sheet.keys)]) if extra else c
                for c in cells
            ]
            left, _ = self.explain(sheet, stripped, diffs)
            left_total += len(left)
            with self.lock:
                self.r.details += [
                    {
                        "sheet": sheet.name,
                        "where": f"{f.caption} = {value}",
                        "key": c.key,
                        "dashboard": c.dashboard,
                        "cube": c.cube,
                    }
                    for c in left
                ]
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
    workers: int = 12,
    published_sheets: list[str] | None = None,
    partial: bool = False,
    published_filters: dict[str, list[dict]] | None = None,
    sheet_fingerprints: dict[str, str] | None = None,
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
        workers: Checks run at once; BigQuery handles them in parallel.
        published_sheets: Every sheet the workbook publishes, from Tableau; None
            when Tableau could not be read. A sheet the file does not list, as
            an entry or a skip, blocks validation: the promise covers every
            published sheet.
        partial: The run checks only named sheets, so it can never validate.
        published_filters: Each published sheet's filters, from Tableau; one
            the file does not list is reported as Missing in Cube.
        sheet_fingerprints: Each worksheet's calculation fingerprint, from
            Tableau; a formula whose sheet fingerprint still matches needs no
            reconfirmation after a republish.
    """
    start = clock()
    r = RunResult(d.key, target, datetime.now(UTC).isoformat(timespec="seconds"))
    ctx = _Ctx(d, cube, wh, r, workers=workers)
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
        r.sheet_fingerprints = dict(sheet_fingerprints or {})
        r.workbook_published = published.isoformat() if published else ""
        r.to_reconfirm = freshness.to_reconfirm(
            d, published, fingerprints, r.sheet_fingerprints
        )
        if published is None:
            r.not_checked.append(("formulas", "Tableau error: workbook date not read"))
    except Exception as exc:  # noqa: BLE001
        r.not_checked.append(("formulas", str(exc)))

    if partial:
        r.not_checked.append(
            ("sheets", "partial run: only the named sheets were checked")
        )
    elif published_sheets is None:
        r.not_checked.append(("sheets", "Tableau error: published sheets not read"))
    else:
        listed = {s.name for s in d.sheets} | {s.worksheet for s in d.sheets}
        for name in published_sheets:
            if name not in listed:
                r.not_checked.append((name, "not in the dashboard file"))

    # A published filter the file does not list is Missing in Cube; it never
    # blocks a check, since Cube never opens on a dashboard default.
    unlisted: dict[str, list[str]] = {}
    for sheet in _live(d):
        listed = {f.caption for f in sheet.filters}
        key = sheet.worksheet or sheet.name
        unlisted[key] = [
            pf["caption"]
            for pf in (published_filters or {}).get(key, [])
            if pf["caption"] not in listed
        ]

    r.asana_task = d.asana_task
    r.cube_host = getattr(cube, "host", "")
    r.members = sorted(
        {
            m
            for s in _live(d)
            for m in [
                *s.cube_query.get("measures", []),
                *s.cube_query.get("dimensions", []),
                *[t["dimension"] for t in s.cube_query.get("timeDimensions", [])],
                *[
                    f["member"]
                    for f in s.cube_query.get("filters", [])
                    if "member" in f
                ],
                *[f.member for f in s.filters if f.member],
            ]
        }
    )
    r.skipped = [(s.name, s.skip) for s in d.sheets if s.skip]
    r.no_formulas = [s.name for s in _live(d) if not s.formulas]

    # 1. Default cells, and what Cube serves.
    def step_1(sheet):
        def default():
            found = ctx.compare(sheet, force_prune=False)
            ctx.cells[sheet.name] = found
            values = compare.effective_values(sheet, year_filter=d.year_filter)
            year = compare.year_in_effect(values, d.year_filter)
            default_sql = ctx.compile(
                compare.cube_query(
                    sheet, values=values, exclude=compare.effective_exclusions(sheet)
                )
            )
            # The guard runs only where pruning would change Cube's SQL.
            if (
                d.prune
                and year
                and compare.prune(default_sql, d.prune, year) != default_sql
            ):
                try:
                    pruned = ctx.compare(sheet, force_prune=True)
                except Exception:  # noqa: BLE001
                    # A pruned query that fails just means no pruning here.
                    pruned = None
                as_found = {c.key: (c.dashboard, c.cube, c.status) for c in found}
                as_pruned = (
                    {c.key: (c.dashboard, c.cube, c.status) for c in pruned}
                    if pruned is not None
                    else None
                )
                with ctx.lock:
                    r.pruned[sheet.name] = as_found == as_pruned
            r.default[sheet.name] = compare.summary(found)
            served_query = compare.cube_query(
                sheet,
                values=compare.effective_values(sheet, year_filter=d.year_filter),
                exclude=compare.effective_exclusions(sheet),
            )
            loaded = cube.load(served_query)
            if loaded.capped:
                with ctx.lock:
                    r.not_checked.append(
                        (sheet.name, "served numbers: Cube's answer hit 50,000 rows")
                    )
                return
            cube_sql = ctx.compile(sheet.cube_query)
            fact_modified = freshness.fact_modified(wh.modified(wh.tables_in(cube_sql)))
            with ctx.lock:
                r.served.append(
                    freshness.served(
                        sheet,
                        found,
                        loaded.rows,
                        loaded.rollup_refreshed,
                        fact_modified,
                    )
                )

        _safely(ctx, sheet, default)

    ctx.step = "default cells"
    ctx.parallel(_live(d), step_1)
    r.steps_reached = 1

    # 2. Every value of every mapped filter, its default dropped, with rules
    # applied to what differs.
    jobs = []
    for sheet in _live(d):
        r.filters[sheet.name] = {}
        r.missing_in_cube[sheet.name] = [
            f.caption
            for f in sheet.filters
            if not f.member and f.missing_in_cube != "not_needed"
        ] + unlisted.get(sheet.worksheet or sheet.name, [])
        jobs += [(sheet, f) for f in sheet.filters if f.member and f.column]

    def step_2(job):
        sheet, f = job

        def each():
            found = ctx.compare(sheet, group_by=[f], testing=f.caption)
            keys = [
                *sheet.keys,
                *[g.column for g in compare.extra_groupings(sheet, [f])],
            ]
            idx = keys.index(f.column)
            values = sorted({c.key[idx] for c in found if c.key[idx] is not None})
            unexplained = ctx.filter_unexplained(sheet, f, found, idx)
            with ctx.lock:
                ctx.domains.setdefault(sheet.name, {})[f.caption] = values
                r.filters[sheet.name][f.caption] = unexplained

        _safely(ctx, sheet, each)

    ctx.step = "filters"
    ctx.parallel(jobs, step_2)
    r.steps_reached = 2

    # trunk-ignore(bandit/B311): seeded sampling for a reproducible check, not security
    rng = random.Random(seed)
    steps = [_combos, _rules, _clusters, _drill_matching]
    for number, step in enumerate(steps, start=3):
        if over():
            break
        ctx.step = STEP_NAMES[step.__name__]
        step(ctx, rng, seed)
        r.steps_reached = number
    if r.steps_reached == len(steps) + 2:
        # Step 7 is the report itself: every step ran.
        r.steps_reached = 7

    # Parallel steps finish in any order; sort what they appended.
    r.served.sort(key=lambda sv: sv.sheet)
    r.details.sort(key=lambda x: (x["sheet"], x["where"], str(x["key"])))
    r.not_checked.sort()
    r.confidence_line = sample.confidence_line(
        r.combos_checked, r.combos_differing, exhaustive=r.exhaustive
    )
    r.seconds = round(clock() - start, 1)
    return r


STEP_NAMES = {
    "_combos": "combinations",
    "_rules": "rules",
    "_clusters": "clusters",
    "_drill_matching": "matching cells",
}


def _combos(ctx: _Ctx, rng: random.Random, seed: int | None) -> None:
    r, sheets = ctx.r, _live(ctx.d)
    r.exhaustive = sample.possible(sheets, ctx.domains) <= 60
    by_name = {s.name: s for s in sheets}
    drawn = sample.draw(sheets, ctx.domains, seed=seed)
    r.combos_target = len(drawn)

    def check(item):
        index, combo = item
        sheet = by_name[combo.sheet]
        # Each combination has its own seeded draw, so a parallel run redraws
        # exactly what a serial run would.
        # trunk-ignore(bandit/B311): seeded sampling for a reproducible check, not security
        own = random.Random(f"{seed}:{index}")

        def one():
            nonlocal combo
            # A combination on fewer than 10 students is redrawn on the same
            # sheet, a few times at most; one never large enough is not checked.
            for _ in range(5):
                values = {k: [v] for k, v in combo.values.items()}
                if not sheet.rows_sql:
                    break
                applied = compare.effective_values(
                    sheet, values, year_filter=ctx.d.year_filter
                )
                where = compare.dash_where(
                    sheet, applied, compare.effective_exclusions(sheet, values)
                )
                rows_sql = sheet.rows_sql.replace("{where}", f"({where})").replace(
                    "{dims}", ""
                )
                n = ctx.query(
                    # trunk-ignore(bandit/B608): SQL built from the dashboard file the analyst writes, run read-only
                    f"SELECT COUNT(DISTINCT {sheet.student_column}) AS n FROM ({rows_sql})"
                ).rows[0]["n"]
                again = sample.redraw(combo, n, sheets, ctx.domains, own)
                if again is None:
                    break
                with ctx.lock:
                    r.combos_redrawn += 1
                combo = again
            else:
                with ctx.lock:
                    r.combos_small += 1
                return
            found = ctx.compare(sheet, values=values)
            differs = False
            if any(c.status != "match" for c in found):
                left, _ = ctx.explain(
                    sheet, found, ctx.student_diffs(sheet, values), sized=False
                )
                differs = bool(left)
                where = ", ".join(f"{k} = {v}" for k, v in combo.values.items())
                with ctx.lock:
                    r.details += [
                        {
                            "sheet": sheet.name,
                            "where": where,
                            "key": c.key,
                            "dashboard": c.dashboard,
                            "cube": c.cube,
                        }
                        for c in left
                    ]
            with ctx.lock:
                r.combos_checked += 1
                r.combos_differing += int(differs)
                if differs:
                    by = r.combos_differing_by_sheet
                    by[sheet.name] = by.get(sheet.name, 0) + 1

        _safely(ctx, sheet, one)

    ctx.parallel(list(enumerate(drawn)), check)


def _rules(ctx: _Ctx, rng: random.Random, seed: int | None) -> None:
    def explain_sheet(sheet):
        found = ctx.cells.get(sheet.name)
        if found is None:
            return

        def explain():
            diffs = ctx.student_diffs(sheet)
            left, _ = ctx.explain(sheet, found, diffs)
            with ctx.lock:
                ctx.diffs[sheet.name] = diffs
                ctx.r.unexplained[sheet.name] = len(left)

        _safely(ctx, sheet, explain)

    ctx.parallel(_live(ctx.d), explain_sheet)
    ctx.r.rules = sorted(ctx.rule_totals.values(), key=lambda res: res.rule)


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
    # A sheet with no student SQL has no students to compare behind a cell.
    for sheet in [s for s in _live(ctx.d) if s.rows_sql]:
        for c in clusters_mod.matching_sample(ctx.cells.get(sheet.name, []), seed=seed):
            pool.append((sheet.name, c))
    # trunk-ignore(bandit/B311): seeded sampling for a reproducible check, not security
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
            by = ctx.r.matching_hidden_by_sheet
            by[name] = by.get(name, 0) + 1
