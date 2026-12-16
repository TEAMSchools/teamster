"""The owner's questions out, and the decisions that answer them back in.

Out: pick the example cell an owner checks by hand and pin each side's SQL to
it. The owner pastes these queries into the BigQuery console under their own
access, and the texts go into a GitHub comment, so the example is never one
person's row: every dimension is a reviewed column and at least `MASK_BELOW`
students stand behind it.

In: turn an approved sort batch, or the answers file built from the owner's
approved subtasks, into decisions. Their reasons are committed to git, so a
note naming a person by email or number is refused. This module runs no
queries and writes no files; it selects and formats saved data.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from . import coverage, explain, pipeline, sort
from .config import (
    ANSWER_CALLS,
    APPROVAL_REF,
    TASK_REF,
    Decision,
    ViewConfig,
    mask_digits,
    note_refusal,
)
from .cube_client import sql_literal
from .decisions import cause_state
from .pipeline import Refusal
from .report import (
    MASK_BELOW,
    CauseAsk,
    RunResult,
    bounded,
    defined_comparisons,
    definition_text,
    is_identifier,
    mask,
    owner_questions,
    question_parts,
    question_reason,
    question_reasons,
    safe_reason,
    without_sql,
)

# BigQuery keeps table history this long, so an as-of query stops working then.
TIME_TRAVEL_DAYS = 7


@dataclass(frozen=True)
class ExplanationSource:
    """Where a view's stored explanations live, for an owner to reproduce a cause.

    `view_file` is the validation file as a command names it (repo-relative
    when known); `base` its directory, which explanation paths are relative to;
    `blob` the branch URL of that directory, or None outside a GitHub clone.
    """

    view_file: str
    base: Path
    blob: str | None = None


# A hand check whose pinned SQL is longer on either side leaves it out (the
# check gives each side's length instead, `report.without_sql`): too long to
# paste into the BigQuery console, or to keep in the questions JSON.
MAX_POSTED_SQL = 20_000
NO_EXAMPLE = (
    "no group cell with 10+ students differs; find an example under your own access"
)


@dataclass(frozen=True)
class HandCheck:
    comparison: str
    cut: str
    dims: tuple[tuple[str, str], ...]
    dashboard: float | None
    cube: float | None
    dashboard_sql: str
    cube_sql: str
    dashboard_usd: float
    cube_usd: float
    expires: datetime
    expired: bool
    # Where the owner reads the dashboard's number: the comparison's sheet, and
    # every filter to set there (the defaults with the cut's own values).
    workbook: str | None = None
    sheet: str | None = None
    filters: dict[str, Any] = field(default_factory=dict)
    # A cause's example that also holds other causes' rows.
    mixed: bool = False
    # The cause's students in the cell, as its explanations counted them
    # (`cell_causes`).
    cause_students: int | None = None


def cell_causes(
    run: RunResult,
    cfg: ViewConfig,
    comparison: str,
    items: list[dict],
    recorded: list[dict],
) -> list[tuple[dict, dict[str, int]]]:
    """Each differing cell of a comparison, with the causes its rows carry and
    how many students each has in it.

    `recorded` is the sort's `cause_students` for the comparison: the
    explanations' own distinct-student counts per cause, cell and cut, used as
    they are. A cause in a cell with no count recorded for it counts 0.

    A cell's rows lie in the open groups with a row in it (`coverage.placed`,
    as `sort` links cells; none when the cell cannot be placed); each group
    carries its sort item's causes (`sort.cause_key`), and a group with
    none carries `""`.

    Returns:
        `[(cell, {cause: students})]` in `run.diff_cells` order.
    """
    spec = next((c for c in cfg.comparisons if c.id == comparison), None)
    by_key = {
        item.get("key"): frozenset(
            sort.cause_key(c.get("side", ""), c.get("label") or "")
            for c in item.get("cause") or []
        )
        or frozenset({""})
        for item in items
        if item.get("kind") == "group"
    }
    groups = [
        (key, g)
        for key, g in sort.groups_by_key(run).items()
        if g.comparison_id == comparison
    ]
    counted: dict[tuple, dict[str, int]] = {}
    for e in recorded:
        key = (e["cut"], tuple(pipeline.value_key(v) for _, v in e["dims"]))
        counted.setdefault(key, {})[e["cause"]] = int(e["n"])
    out = []
    for cell in run.diff_cells:
        if cell["comparison"] != comparison:
            continue
        held: dict[str, int] = {}
        dims = {k: v for k, v in cell["dims"]}
        names = [p.cube for p in pipeline.group_dims(spec)] if spec else []
        key = (
            cell.get("cut", "{}"),
            tuple(pipeline.value_key(dims.get(n)) for n in names),
        )
        # Only a cell whose dims are the counted columns has a count.
        if set(dims) == set(names):
            held = dict(counted.get(key, {}))
        pool = [g for _, g in groups]
        inside = (coverage.placed(cell, pool, spec) if spec else None) or []
        for key, g in groups:
            if not any(g is p for p in inside):
                continue
            for cause in by_key.get(key, frozenset({""})):
                held.setdefault(cause, 0)
        out.append((cell, held))
    return out


def example_cell(
    run: RunResult,
    comparison: str,
    cause: str | None = None,
    cells: list | None = None,
    kind: str | None = None,
) -> dict | None:
    """Pick the differing cell an owner can check without seeing a person.

    Args:
        run: The saved run.
        comparison: The comparison id.
        cause: A cause question's cause (`sort.cause_key`): the cell must
            hold `MASK_BELOW` or more of its students (`cell_causes`), so the
            question's words cannot single one out; the most wins.
        cells: `cell_causes` for the comparison; without it, `cause` is
            not used.
        kind: Only cells of this `kind` (`formula` or `cells`, as `compare` saved
            it; a cell saved without one is `cells`), so a formula question's
            example is a formula cell: one where every row matched, or one
            the formula check filed, whose 2 numbers can still include its
            unmatched rows.

    Returns:
        The cell with the largest absolute difference whose dims are all
        reviewed columns and whose `n_students` is at least `MASK_BELOW`; ties
        go to the lowest `key`. With `cause`, the cell where the cause holds
        the most students, then the largest difference, with
        `cause_students` and `mixed` (other causes' rows in it too). None
        when no cell qualifies.
    """
    ok = [
        c
        for c in run.diff_cells
        if c["comparison"] == comparison
        and kind in (None, c.get("kind", "cells"))
        and not any(is_identifier(column) for column, _ in c["dims"])
        and c["n_students"] is not None
        and c["n_students"] >= MASK_BELOW
        and c["dashboard"] is not None
        and c["cube"] is not None
    ]
    if cause is not None and cells is not None:
        held = {id(cell): causes for cell, causes in cells}
        sure = [
            (held[id(c)][cause], c)
            for c in ok
            if held.get(id(c), {}).get(cause, 0) >= MASK_BELOW
        ]
        if not sure:
            return None
        students, best = min(
            sure,
            key=lambda sc: (
                -sc[0],
                -abs(sc[1]["dashboard"] - sc[1]["cube"]),
                sc[1]["key"],
            ),
        )
        return {
            **best,
            "mixed": len(held[id(best)]) > 1,
            "cause_students": students,
        }
    if not ok:
        return None
    best = min(ok, key=lambda c: (-abs(c["dashboard"] - c["cube"]), c["key"]))
    return {**best, "mixed": False, "cause_students": None}


def _predicate(column: str, key: str) -> str:
    """Match a column against the text `pipeline.value_key` made of its value.

    `_key` writes NULL as '', numbers as plain decimals and booleans as
    true/false, so a bare `column = '7'` fails on a number and `= ''` misses a
    NULL. A date or text key compares as a string literal, which BigQuery
    coerces against a DATE or TIMESTAMP column.
    """
    if key == "":
        return f"{column} IS NULL"
    if key.lower() in ("true", "false"):
        return f"LOWER(CAST({column} AS STRING)) = {sql_literal(key.lower())}"
    try:
        number = Decimal(key)
    except InvalidOperation:
        number = None
    if number is not None and number.is_finite():
        return f"SAFE_CAST({column} AS NUMERIC) = {format(number.normalize(), 'f')}"
    return f"{column} = {sql_literal(key)}"


def _pinned(sql: str, pairs: list[tuple[str, str]]) -> str:
    """Wrap `sql` to the cell; unchanged for a total cell with no dims."""
    if not pairs:
        return sql
    where = " AND ".join(_predicate(name, value) for name, value in pairs)
    # trunk-ignore(bandit/B608): names come from validated config and values are literal-escaped
    return f"SELECT * FROM (\n{sql}\n) WHERE {where}"


def hand_check(
    run: RunResult,
    cfg: ViewConfig,
    comparison: str,
    now: datetime,
    cause: str | None = None,
    cells: list | None = None,
    kind: str | None = None,
) -> HandCheck | None:
    """Wrap each side's saved as-of SQL to return just the example cell.

    The Cube side outputs Cube member names; the dashboard side outputs the
    dashboard column names, which `cfg` maps from the member names.

    Args:
        run: The saved run.
        cfg: The view's config, for the dashboard column names.
        comparison: The comparison id.
        now: The current time, to decide whether the as-of SQL still runs.
        cause: For a cause question, its cause; see `example_cell`.
        cells: `cell_causes` for the comparison, with `cause`.
        kind: The cell kind the example must have; see `example_cell`.

    Returns:
        None when there is no example cell, no saved SQL or `cell_sql_usd`
        entry for its cut, or a dim the comparison does not map.
    """
    cell = example_cell(run, comparison, cause, cells, kind)
    cmp = next((c for c in cfg.comparisons if c.id == comparison), None)
    sql = run.cell_sql.get(comparison, {}).get(cell["cut"]) if cell else None
    usd = run.cell_sql_usd.get(comparison, {}).get(cell["cut"]) if cell else None
    if not (cell and cmp and sql and usd):
        return None
    names = {d.cube: d.dashboard for d in cmp.dims}
    if any(member not in names for member, _ in cell["dims"]):
        return None
    cube_pairs = [(member, value) for member, value in cell["dims"]]
    dash_pairs = [(names[member], value) for member, value in cell["dims"]]
    expires = run.moment_of(comparison).start + timedelta(days=TIME_TRAVEL_DAYS)
    # The cut is `pipeline.cut_label` JSON; the round trip writes a YAML date
    # default as the text the comment's JSON block can carry.
    filters = json.loads(
        json.dumps({**cmp.defaults, **json.loads(cell["cut"])}, default=str)
    )
    return HandCheck(
        comparison=comparison,
        cut=cell["cut"],
        dims=tuple(cube_pairs),
        dashboard=cell["dashboard"],
        cube=cell["cube"],
        dashboard_sql=_pinned(sql[0], dash_pairs),
        cube_sql=_pinned(sql[1], cube_pairs),
        dashboard_usd=usd[0],
        cube_usd=usd[1],
        expires=expires,
        expired=now >= expires,
        workbook=cmp.workbook,
        sheet=cmp.sheet,
        filters=filters,
        mixed=cell["mixed"],
        cause_students=cell["cause_students"],
    )


def _covers(d: Decision, stub: dict) -> bool:
    """True when a sort item's stub is the item `d` covers, by its key fields.

    A cause decision names no item; the sort marks what it decides. A
    `formula` decision covers its comparison's formula item alone.
    """
    if d.cause:
        return False
    if d.missing_cut or d.missing_filter:
        return (d.missing_cut, d.missing_filter) == (
            stub.get("missing_cut", ""),
            stub.get("missing_filter", ""),
        )
    # No decision covers a cell set: the sort closes covered cells itself.
    if stub.get("comparison") != d.comparison or stub.get("cells"):
        return False
    if d.formula or stub.get("formula"):
        return d.formula and stub.get("formula") is True
    group = stub.get("group") or {}
    return group.get("column") == (d.group.get("column") or "") and bool(
        {str(v) for v in group.get("values", [])}
        & {str(v) for v in d.group.get("values", [])}
    )


def _cause_evidence(asks: list[tuple[str, CauseAsk]]) -> list[str]:
    """A cause question's evidence: its words and the leads.

    No counts: the question's `counts` (the bullet's own) carry them. The
    leads name the model docs on each comparison, never a member description.
    """
    d = asks[0][1].decision
    return [
        f"cause ({d.cause.get('side')} side): {d.cause.get('label')}",
        *dict.fromkeys(a.lead for _, a in asks if a.lead),
    ]


def _shown_number(x: float | None) -> str | None:
    """Mask a whole number under `MASK_BELOW`, whatever the measure is called.

    A measure's name does not say whether it counts people, so any whole value
    under `MASK_BELOW` reads as `mask` labels it; a rate or other fraction
    prints as it is.
    """
    if x is None:
        return None
    if float(x).is_integer() and x < MASK_BELOW:
        return mask(int(x))
    return f"{x:g}"


def _check_json(view: str, check: HandCheck) -> dict:
    """A hand check as JSON, its two numbers masked like the comment's counts.

    Two whole numbers that differ by under 10 both read `<masked>`: their
    difference would post a small count of the cell's students. The cause's
    students post as a bound: for a measure that counts students, the two
    numbers less an exact cause count would post the other causes' students.
    """
    dashboard, cube = _shown_number(check.dashboard), _shown_number(check.cube)
    d, c = check.dashboard, check.cube
    if (
        d is not None
        and c is not None
        and float(d).is_integer()
        and float(c).is_integer()
        and 0 < abs(d - c) < MASK_BELOW
    ):
        dashboard = cube = "<masked>"
    return {
        "view": view,
        **asdict(check),
        "dims": [list(pair) for pair in check.dims],
        "dashboard": dashboard,
        "cube": cube,
        "cause_students": (
            None if check.cause_students is None else bounded(check.cause_students)
        ),
        "expires": check.expires.isoformat(),
    }


def _cube_query(cfg: ViewConfig, check: HandCheck) -> dict:
    """The example cell as a Cube `load` query: its cut, with its dims pinned."""
    comparison = next(c for c in cfg.comparisons if c.id == check.comparison)
    query = pipeline.cell_query(cfg.view, comparison, json.loads(check.cut or "{}"))
    query["filters"] = query["filters"] + [
        {
            "member": pipeline.member_name(cfg.view, member),
            "operator": "equals",
            "values": [value],
        }
        for member, value in check.dims
    ]
    return query


def reproduce_json(
    view: str,
    ask: CauseAsk,
    run: RunResult,
    cfg: ViewConfig,
    source: ExplanationSource | None,
    now: datetime,
    cells: list | None = None,
) -> dict:
    """How an owner reproduces one comparison's part of a cause question.

    `cells` is `cell_causes` for the comparison: the example cell is then one
    holding this cause's rows (`example_cell`).

    Returns:
        `comparison`, `cube` (the example cell as a `load` query and where to
        read the dashboard's, or None without an example cell), and `explanations`:
        per stored explanation and cause bucket, its `reproduce` query on today's
        tables (None without one), the `explain` command that re-explains it
        at the run's moment until `expires`, the `after` commands once that
        has passed, and the explanation file's `path` and branch `url`.
    """
    cid = ask.decision.comparison
    check = hand_check(run, cfg, cid, now, _ask_cause(ask), cells)
    cube = None
    if check:
        # The hand check carries the pinned SQL; this is where to read the cell.
        where = _check_json(view, check)
        for key in ("dashboard_sql", "cube_sql", "dashboard_usd", "cube_usd"):
            where.pop(key)
        cube = {"query": _cube_query(cfg, check), "dashboard": where}
    file = source.view_file if source else f"<{view} validation file>"
    explanations = []
    for path, bucket in ask.explanations:
        stored = (source.base / path) if source else None
        try:
            explanation = explain.read_explanation(stored) if stored else None
        except OSError, Refusal:
            explanation = None
        explanations.append(
            {
                "bucket": bucket,
                "reproduce": _checked_reproduce(cfg, explanation, bucket),
                "explain": (
                    f"explain {file} --comparison "
                    f"{explanation.comparison if explanation else cid} --bucket "
                    f"{explanation.bucket if explanation else '<bucket>'}"
                ),
                "after": [f"validate {file} --all"],
                "expires": (
                    run.moment_of(cid).start + timedelta(days=TIME_TRAVEL_DAYS)
                ).isoformat(),
                "path": path,
                "url": f"{source.blob}/{path}" if source and source.blob else None,
            }
        )
    return {"view": view, "comparison": cid, "cube": cube, "explanations": explanations}


def _checked_reproduce(cfg: ViewConfig, explanation, bucket: str) -> str | None:
    """An explanation's reproduce query for one bucket, checked again before it posts.

    `explain` checks it, but the block is comment lines, which an
    explanation's fingerprint ignores: an edit after `explain` would post
    unchecked.
    A query that fails the check is left out, as if the explanation had none.
    """
    sql = explanation.reproduce.get(bucket) if explanation else None
    comparison = next(
        (c for c in cfg.comparisons if explanation and c.id == explanation.comparison),
        None,
    )
    if sql is None or comparison is None:
        return None
    try:
        explain.check_reproduce(
            sql, explain.grain_names(comparison), explain.identifying(comparison)
        )
    except Refusal:
        return None
    return sql


def _ask_cause(ask: CauseAsk) -> str:
    """A cause question's cause, as `cell_causes` names it."""
    cause = ask.decision.cause
    return sort.cause_key(cause.get("side", ""), cause.get("label") or "")


def _rank(check: HandCheck) -> tuple:
    """Order a cause's examples: the most of its students, then the widest gap."""
    gap = abs((check.dashboard or 0) - (check.cube or 0))
    return (-(check.cause_students or 0), -gap, check.comparison)


def merged_reproduce(
    parts: list[dict], examples: set[tuple[str, str]] | None = None
) -> dict:
    """A cause question's `reproduce_json` parts, each thing said once.

    Returns:
        `queries`: each distinct count query, as `bucket` and `sql`.
        `explanations`:
        per explanation file and cause bucket, `bucket`, `query` (its index in
        `queries`, None without one), `path` (relative to the validation
        file's directory) and `explain` (the commands that re-explain it, which
        the posted JSON leaves out). `blob`: the branch link `<blob>/<path>`
        opens an explanation file at, or None. `cube`: per
        comparison with an example cell (only those in `examples`, as
        `(key, comparison)` with a part's validation file `key`, which
        defaults to its `view`, when given), its `view`, `comparison` and
        `query`; the question's hand check for that comparison says where to
        read the dashboard's number. `expires`, and `after` (the commands once
        it has passed, per validation file).
    """
    queries: list[dict] = []
    explanations: dict[tuple, dict] = {}
    cube, after, expires, blob = [], [], None, None
    for part in parts:
        # By file, not view: 2 files on one view can share a comparison id.
        key = part.get("key", part["view"])
        shown = examples is None or (key, part["comparison"]) in examples
        if part["cube"] and shown:
            cube.append(
                {
                    "view": part["view"],
                    "comparison": part["comparison"],
                    "query": part["cube"]["query"],
                }
            )
        for p in part["explanations"]:
            query = None
            if p["reproduce"]:
                entry = {"bucket": p["bucket"], "sql": p["reproduce"]}
                if entry not in queries:
                    queries.append(entry)
                query = queries.index(entry)
            if p["url"]:
                blob = p["url"][: -len(p["path"]) - 1]
            merged = explanations.setdefault(
                (p["path"], p["bucket"]),
                {
                    "bucket": p["bucket"],
                    "query": query,
                    "path": p["path"],
                    "explain": [],
                },
            )
            if p["explain"] not in merged["explain"]:
                merged["explain"].append(p["explain"])
            after += [a for a in p["after"] if a not in after]
            expires = min(expires or p["expires"], p["expires"])
    return {
        "queries": queries,
        "explanations": list(explanations.values()),
        "blob": blob,
        "cube": cube,
        "expires": expires,
        "after": after,
    }


def questions_json(
    runs: list[RunResult],
    configs: list[ViewConfig],
    definitions: dict,
    sorts: dict[str, dict],
    now: datetime,
    causes: dict[str, list[CauseAsk]] | None = None,
    sources: dict[str, ExplanationSource] | None = None,
) -> list[dict]:
    """List the owner-review comment's questions for the owner's Claude session.

    Every string is text the comment's markdown shows, masked the same way:
    counts, the reason and definitions come from `report`, and sort evidence
    is scrubbed like the reason. A sort item's `stub` holds real values, so
    it is read here only to match items to decisions and never copied.

    Args:
        runs: The runs the comment renders.
        configs: Their views' configs, for each hand check's column names.
        definitions: Per view, per comparison id, `dashboard` and `cube` text.
        sorts: Per view, its `sort.json`; a view without one has no
            evidence. Items still in `investigate` are left out, so
            `record-answers` never reads one as an answer.
        now: The current time, to say whether the pinned SQL still runs.
        causes: Per view, the owner's cause questions (`sort.cause_asks`).
        sources: Per view, where its stored explanations live, for a cause
            question's `reproduce` block.

    Returns:
        One dict per question in the comment's order: `id` (`Q1`, ...),
        `reason`, `decisions` (ids), `views`, `definitions` (`dashboard` and
        `cube`, one `<comparison> in <view>: <text>` line each), `evidence`,
        `counts` (the bounded parts of its bullet), `hand_checks` (one per
        comparison and kind with an example cell, and per view 1 `none` entry listing
        the `comparisons` without one, to find an example locally; a cause
        question, one rule, has 1 example across its comparisons, or the
        `none` entries), and the
        earliest `moment` among its comparisons with when its pinned SQL `expires`
        and whether it has `expired`; a cause question also has `reproduce`
        (`merged_reproduce` over the comparisons it covers).
    """
    by_run = {r.key: r for r in runs}
    by_cfg = {c.key: c for c in configs}
    held: dict[tuple[str, str], list] = {}

    def cells_of(view: str, cid: str) -> list:
        """`cell_causes` of a comparison, worked out once per review."""
        if (view, cid) not in held:
            loaded = sorts.get(view, {})
            # `sort.checked_sort` refuses a sort written before `sort`
            # recorded these, so a missing entry is a comparison with none.
            recorded = loaded.get("cause_students", {}).get(cid, [])
            held[view, cid] = cell_causes(
                by_run[view], by_cfg[view], cid, loaded.get("items", []), recorded
            )
        return held[view, cid]

    def covered(view: str, decisions) -> list[dict]:
        # An item still in `investigate` is with the analyst, never evidence.
        return [
            item
            for d in decisions
            for item in sorts.get(view, {}).get("items", [])
            if item.get("suggestion") != "investigate"
            and _covers(d, item.get("stub") or {})
        ]

    def evidence_of(view: str, d: Decision) -> list[str]:
        """A decision's posted evidence lines.

        A holding `formula` decision quiets its cells, so a `sort` after it
        lists no item for them: their evidence comes from the run itself.
        """
        if not d.formula:
            return [
                line for item in covered(view, [d]) for line in item.get("evidence", [])
            ]
        return [
            line
            for quieted, diff in by_run[view].applied.quiet_cells
            if quieted is d
            for line in sort.formula_evidence(by_run[view], diff)[2]
        ]

    out = []
    for n, q in enumerate(owner_questions(runs, causes), start=1):
        # The first element of each pair is a validation file's key; the
        # owner reads the view's name.
        keys = list(dict.fromkeys(key for key, _ in q["decisions"]))
        views = list(dict.fromkeys(by_run[k].view for k in keys))

        defs: dict[str, list[str]] = {"dashboard": [], "cube": []}
        for key in keys:
            shown = defined_comparisons([q], key)
            for cid, sides in sorted(definitions.get(key, {}).items()):
                if cid in shown:
                    for side in defs:
                        defs[side].append(
                            f"`{cid}` in `{by_run[key].view}`: "
                            f"{definition_text(sides[side])}"
                        )

        lines = (
            _cause_evidence(q["asks"])
            if "asks" in q
            else [line for view, d in q["decisions"] for line in evidence_of(view, d)]
        )
        evidence = list(dict.fromkeys(safe_reason(line, q["hidden"]) for line in lines))

        # A cause question's example holds that cause's rows.
        asked = {
            (view, ask.decision.comparison): _ask_cause(ask)
            for view, ask in q.get("asks", [])
        }
        found, none = [], {}
        for view, cid, kind in q["comparisons"]:
            cfg = by_cfg.get(view)
            cause = asked.get((view, cid))
            check = (
                hand_check(
                    by_run[view],
                    cfg,
                    cid,
                    now,
                    cause,
                    cells_of(view, cid) if cause else None,
                    # A formula question's example is a formula cell.
                    "formula" if kind == "formula" else None,
                )
                if cfg
                else None
            )
            # A comparison with a group part and a formula part gets 2
            # examples, or one when both pick the same cell.
            if check:
                if (view, check) not in found:
                    found.append((view, check))
            elif cid not in none.get(view, []):
                none.setdefault(view, []).append(cid)
        if asked and found:
            # One rule asked once: one example, the cell holding the cause's
            # rows alone if any comparison has one, then the widest gap.
            found = [min(found, key=lambda vc: _rank(vc[1]))]
            none = {}
        checks = [_check_json(by_run[key].view, check) for key, check in found]
        checks = [
            without_sql(c)
            if max(len(c["dashboard_sql"]), len(c["cube_sql"])) > MAX_POSTED_SQL
            else c
            for c in checks
        ]
        checks += [
            {"none": NO_EXAMPLE, "view": by_run[key].view, "comparisons": cids}
            for key, cids in none.items()
        ]

        # Each comparison's rows were read at its own moment; a question with
        # no comparison (a missing cut or filter) reads its views'.
        moment = min(
            [by_run[v].moment_of(cid) for v, cid, _ in q["comparisons"] if v in by_run]
            or [by_run[k].moment for k in keys],
            key=lambda m: m.start,
        )
        expires = moment.start + timedelta(days=TIME_TRAVEL_DAYS)
        extra = {}
        if "asks" in q:
            extra["reproduce"] = merged_reproduce(
                [
                    {
                        **reproduce_json(
                            by_run[view].view,
                            ask,
                            by_run[view],
                            by_cfg[view],
                            (sources or {}).get(view),
                            now,
                            cells_of(view, ask.decision.comparison),
                        ),
                        "key": view,
                    }
                    for view, ask in q["asks"]
                    if view in by_cfg
                ],
                {(key, check.comparison) for key, check in found},
            )
        # Only a merged question with differing reasons gets the list; a JSON
        # read without it still has the one `reason` string.
        reasons = question_reasons(q)
        out.append(
            {
                "id": f"Q{n}",
                "reason": question_reason(q),
                **({"reasons": reasons} if len(reasons) > 1 else {}),
                "decisions": [d.id for _, d in q["decisions"]],
                "views": views,
                "definitions": defs,
                "evidence": evidence,
                "counts": question_parts(q),
                "hand_checks": checks,
                "moment": moment.to_json(),
                "expires": expires.isoformat(),
                "expired": now >= expires,
                **extra,
            }
        )
    return out


# --- decisions in ------------------------------------------------------------


class AnswerError(Exception):
    """An approved batch or an approved-answers file cannot be written as decisions.

    Raised before anything is written, so nothing from that batch or file
    lands in any file.
    """


@dataclass(frozen=True)
class Answer:
    """One approved answer, to the question with id `question`.

    `call` is one of `config.ANSWER_CALLS`. `approval` is the approved Asana
    subtask that carries the owner's answer. `task` is the issue opened for
    `fix_source`.
    """

    question: str
    decisions: tuple[str, ...]
    call: str
    note: str
    task: str = ""
    approval: str = ""


# A fence may be indented, as under a list item.
_JSON_BLOCK = re.compile(
    r"^[ \t]*```json[ \t]*\n(.*?)^[ \t]*```[ \t]*$", re.MULTILINE | re.DOTALL
)


def _text(
    entry: dict, key: str, where: str, *, required: bool = True, strip: bool = True
) -> str:
    value = entry.get(key, "")
    if not isinstance(value, str) or (required and not value.strip()):
        raise AnswerError(f"{where}: `{key}` must be non-empty text")
    return value.strip() if strip else value


def parse_answers(body: str) -> list[Answer]:
    """Read the approved answers from the one fenced `json` block of a file.

    The block is a list of `{"question": "Q<n>", "decisions": [<id>, ...],
    "call": <call>, "note": <text>, "approval": <link>, "task": <link>}`;
    `task` is needed only for `fix_source` and refused on any other call.

    Raises:
        AnswerError: The file has no or several `json` blocks, the block is
            not a non-empty list of answers, a call is not in
            `config.ANSWER_CALLS`, a note is empty, an approval is not an
            https://app.asana.com/ link, or a task is missing, misplaced, or
            not an https:// link or #<issue>.
    """
    # An answers file may end its lines with CRLF.
    blocks = _JSON_BLOCK.findall(body.replace("\r\n", "\n"))
    if len(blocks) != 1:
        raise AnswerError(
            f"the answers file needs exactly 1 fenced json block; it has {len(blocks)}"
        )
    try:
        data = json.loads(blocks[0])
    except json.JSONDecodeError as exc:
        raise AnswerError(f"the json block is not JSON ({exc})") from exc
    if not isinstance(data, list) or not data:
        raise AnswerError("the json block must be a list of at least 1 answer")

    out = []
    for i, entry in enumerate(data):
        where = f"answer {i + 1}"
        if not isinstance(entry, dict):
            raise AnswerError(f"{where}: must be an object")
        question = where = _text(entry, "question", where)
        decisions = entry.get("decisions")
        if (
            not isinstance(decisions, list)
            or not decisions
            or not all(isinstance(d, str) and d for d in decisions)
        ):
            raise AnswerError(f"{where}: `decisions` must list at least 1 decision id")
        call = _text(entry, "call", where)
        if call == "domain_owner":
            raise AnswerError(
                f"{where}: an approved subtask always proposes 1 of "
                f"{', '.join(ANSWER_CALLS)}; got domain_owner"
            )
        if call not in ANSWER_CALLS:
            raise AnswerError(
                f"{where}: call must be one of {', '.join(ANSWER_CALLS)}; got {call!r}"
            )
        approval = _text(entry, "approval", where, required=False)
        if not APPROVAL_REF.fullmatch(approval):
            raise AnswerError(
                f"{where}: approval must be an https://app.asana.com/ link to "
                f"the approved subtask; got {approval!r}"
            )
        task = _text(entry, "task", where, required=False)
        if call == "fix_source" and not task:
            raise AnswerError(f"{where}: fix_source needs a task")
        if task and call != "fix_source":
            raise AnswerError(f"{where}: only fix_source takes a task; got {call}")
        if task and not TASK_REF.fullmatch(task):
            raise AnswerError(
                f"{where}: task must be an https:// link or #<issue>; got {task!r}"
            )
        out.append(
            Answer(
                question=question,
                decisions=tuple(decisions),
                call=call,
                note=_text(entry, "note", where),
                task=task,
                approval=approval,
            )
        )
    return out


@dataclass(frozen=True)
class Change:
    """What one answer does to one decision in the file at `path`."""

    path: str
    decision: str
    question: str
    call: tuple[str, str]
    task: tuple[str, str]
    reason: tuple[str, str]


def answer_changes(
    answers: list[Answer], configs: list[tuple[str, ViewConfig]]
) -> list[Change]:
    """Match each answer to its decisions and say what it changes.

    The new reason is `<old reason> Owner: <note> (approved: <link>)`, unless
    the reason already ends that way: recording the same file twice adds it
    once. The new task is the file's
    `tasks.cube_fix` for `fix_cube`, `tasks.dashboard_fix` for
    `fix_dashboard`, the answer's own task for `fix_source`, and unchanged for
    `deliberate`.

    Args:
        answers: The parsed approved answers.
        configs: Each validation file's path and config.

    Raises:
        AnswerError: Any answer does not fit, which refuses the whole answers file:
            a decision id is in none of the files or in several, or is
            answered twice; a decision is not `domain_owner`, unless it
            already holds this answer's call and its reason ends with this
            answer's owner suffix (so the same answer recorded twice is
            already recorded, and another approval link is refused); a note
            carries what `NOTE_REFUSALS` keeps out; or a fix call's file has
            no `tasks:` entry for it.
    """
    out = []
    seen: set[str] = set()
    for a in answers:
        if what := note_refusal(a.note):
            raise AnswerError(
                f"{a.question}: the note has {what}; ask the owner to reword it"
            )
        for decision_id in a.decisions:
            if decision_id in seen:
                raise AnswerError(
                    f"{a.question}: decision {decision_id!r} is answered twice"
                )
            seen.add(decision_id)
            found = [
                (path, cfg, d)
                for path, cfg in configs
                for d in cfg.decisions
                if d.id == decision_id
            ]
            if not found:
                raise AnswerError(
                    f"{a.question}: no decision {decision_id!r} in the files given"
                )
            if len(found) > 1:
                raise AnswerError(
                    f"{a.question}: decision {decision_id!r} is in "
                    f"{', '.join(path for path, _, _ in found)}; which is meant "
                    "is unclear"
                )
            ((path, cfg, d),) = found
            owner = f" Owner: {a.note} (approved: {a.approval})"
            if d.call == a.call and not d.reason.endswith(owner):
                raise AnswerError(
                    f"{a.question}: decision {decision_id!r} is already {d.call} "
                    "under another approval or note; if the owner re-approved, "
                    "edit its reason by hand"
                )
            if d.call not in ("domain_owner", a.call):
                raise AnswerError(
                    f"{a.question}: decision {decision_id!r} is {d.call}, not "
                    "domain_owner; it no longer matches the question"
                )
            task = d.task
            key = {"fix_cube": "cube_fix", "fix_dashboard": "dashboard_fix"}.get(a.call)
            if key:
                if key not in cfg.tasks:
                    raise AnswerError(
                        f"{a.question}: {path} has no `tasks.{key}` for {a.call}; "
                        "add it first"
                    )
                task = cfg.tasks[key]
            elif a.call == "fix_source":
                task = a.task
            reason = d.reason
            if not reason.endswith(owner):
                reason = reason.rstrip() + owner
            out.append(
                Change(
                    path=path,
                    decision=decision_id,
                    question=a.question,
                    call=(d.call, a.call),
                    task=(d.task, task),
                    reason=(d.reason, reason),
                )
            )
    return out


_STUB_KEYS = ("comparison", "formula", "missing_cut", "missing_filter")


def _owner(entry: dict, where: str) -> bool:
    """Whether the entry relays the owner's call (`"owner": true`)."""
    owner = entry.get("owner", False)
    if not isinstance(owner, bool):
        raise AnswerError(f"{where}: `owner` must be true or false")
    return owner


def answered(decision: dict, call: str, reason: str, task: str) -> dict:
    """The file's decision with the owner's call and reason written in.

    `task` is set when not empty. A cause or formula decision also takes
    `answer`, so `ask-owner` asks it no more; no other kind does.
    """
    out = {**decision, "call": call, "reason": reason}
    if task:
        out["task"] = task
    if out.get("cause") or out.get("formula"):
        out["answer"] = call
    return out


def _file_cause(d: Decision) -> dict:
    """A cause decision from the file as the dict `write_decision` takes."""
    out: dict = {
        "id": d.id,
        "comparison": d.comparison,
        "cause": dict(d.cause),
        "call": d.call,
        "reason": d.reason,
    }
    if d.task:
        out["task"] = d.task
    if d.answer:
        out["answer"] = d.answer
    out["fingerprints"] = dict(d.fingerprints)
    return out


def _explanations_by_cause(items: list[dict]) -> dict[tuple, set[str]]:
    """Each cause's explanation files across the sort's explained row groups."""
    out: dict[tuple, set[str]] = {}
    for item in items:
        if sort.decidable(item):
            for c in item["cause"]:
                key = (
                    item["comparison"],
                    c.get("side"),
                    mask_digits(c.get("label", "")),
                )
                # A reconcile has no file; its filter's fingerprint stands in.
                explanation = item["explanation"]
                out.setdefault(key, set()).add(
                    explanation.get("path") or explanation["fingerprint"]
                )
    return out


def _comparison_decision(
    entry: dict,
    where: str,
    decision_id: str,
    loaded: dict,
    fingerprints: dict[str, dict[str, str]],
    existing: list[Decision] | tuple[Decision, ...],
    batch: list[dict],
) -> dict:
    """An approved `{id, comparison, call, reason}` entry as a comparison
    decision (`all_groups`), which closes every open row group of the
    comparison, explained or not. The file's comparison decision on it is
    re-approved under its own id on the run's fingerprints.

    Raises:
        AnswerError: The entry also names an item, its call is not
            `deliberate`, its reason is empty or carries what
            `NOTE_REFUSALS` keeps out, the run has no fingerprints for the
            comparison, the sort lists no open row group of it, the id is
            another decision's, or the comparison already has a comparison
            decision under another id or in this batch.
    """
    if "item" in entry:
        raise AnswerError(f"{where}: name either `item` or `comparison`, not both")
    comparison = _text(entry, "comparison", where)
    call = _text(entry, "call", where)
    if call != "deliberate":
        raise AnswerError(
            f"{where}: a comparison decision is deliberate, not {call}; to ask "
            "for a fix or the owner, explain and decide the causes instead"
        )
    reason = _text(entry, "reason", where)
    if what := note_refusal(reason):
        raise AnswerError(f"{where}: the reason has {what}; reword it")
    task = _text(entry, "task", where, required=False)
    fp = fingerprints.get(comparison) or {}
    if not (fp.get("cube") and fp.get("dashboard")):
        raise AnswerError(f"{where}: the run has no fingerprints for {comparison!r}")
    if not any(
        item.get("kind") == "group"
        and (item.get("comparison") or (item.get("stub") or {}).get("comparison"))
        == comparison
        for item in loaded.get("items", [])
    ):
        raise AnswerError(
            f"{where}: the sort lists no open row group of {comparison!r} to close"
        )
    if any(d.get("all_groups") and d["comparison"] == comparison for d in batch):
        raise AnswerError(f"{where}: {comparison!r} is approved twice")
    was = next(
        (d for d in existing if d.all_groups and d.comparison == comparison), None
    )
    if was is not None and was.id != decision_id:
        raise AnswerError(
            f"{where}: {was.id!r} already decides every open row group of "
            f"{comparison!r}; approve it under that id to re-approve it"
        )
    if was is None and any(d.id == decision_id for d in existing):
        raise AnswerError(
            f"{where}: decisions already has {decision_id!r}; pick a new id"
        )
    return {
        "id": decision_id,
        "comparison": comparison,
        "all_groups": True,
        "call": call,
        "reason": reason,
        **({"task": task} if task else {}),
        "fingerprints": {"cube": fp["cube"], "dashboard": fp["dashboard"]},
    }


def approved_decisions(
    approved: list,
    loaded: dict,
    fingerprints: dict[str, dict[str, str]],
    existing: list[Decision] | tuple[Decision, ...] = (),
    formulas: dict[str, dict[str, str]] | None = None,
    *,
    held: Iterable[str] = (),
) -> list[dict]:
    """Turn an approved sort batch into decisions, in the file's key order.

    An explained row group (a stored explanation's, or the reconcile's for a sheet
    filter) is decided on its causes, never on a column value: an entry
    decides one cause of one item, `{comparison, cause: {side, label}, call,
    reason, task, fingerprints}`, whose fingerprints are the comparison's and
    the explanation's. An item with several causes takes one entry per cause, each
    naming it in `cause`, so each cause gets its own call; the item is
    decided once every cause is. A cause or formula difference already decided
    keeps its decision unless the entry says `"owner": true`, which re-approves
    it in place, whatever call it holds; without it, a cause entry must have
    the decision's call and a formula entry refuses. An owner entry names a
    held formula difference as `<comparison>:formula` even when the sort no
    longer lists it. A cause or formula decision that no longer holds is
    re-approved by approving its item again, whoever made the call: call,
    reason, task and fingerprints are rewritten, under its own id unless the
    new call is `domain_owner`, which takes the entry's id (not in the file).
    The owner's `answer:` says who made the call the decision holds, so a
    re-approval drops it, and an entry with `"owner": true` writes
    `answer: <call>`, on a new decision too. Entries on one cause must agree on
    the call and merge into one decision, with the reason, task and any new id
    of the first entry that says `owner`, else of the first entry; whether it
    gets `answer:` never depends on their order. A label's ID-shaped numbers
    are written `<n>`.

    Every other item takes its key fields from the sort item's `stub`,
    which holds its real values; a formula difference's is `formula: true`.
    Any other kind takes the comparison's `{cube, dashboard}` from the run's
    fingerprints. A formula difference records instead what holds it by kind
    of difference (`decisions.formula_fingerprints`, passed as `formulas`) and
    no SQL fingerprint, so a changed formula or kind later sends it to
    re-confirm (`decisions.apply`). A missing cut or filter covers the view,
    so it takes neither a comparison nor fingerprints. A cell set takes no
    decision.

    An entry naming a `comparison` in place of an `item` is a comparison
    decision (`_comparison_decision`): `deliberate` only, it closes every
    open row group of the comparison, those still in `investigate` too.

    Args:
        approved: `[{"id", "call", "reason", "task", "item", "cause", "owner"}]`;
            `item` is a sort item id, `task` may be empty, `cause` (the
            cause's words) is needed only on an item with several causes, and
            `owner` (a boolean, default false) says the call is the owner's,
            relayed by the analyst. Or
            `{"id", "comparison", "call": "deliberate", "reason"}`.
        loaded: The view's `sort.json`, marked by `sort.mark_decided`.
        fingerprints: The latest run's fingerprints per comparison id.
        existing: The file's decisions.
        formulas: Per comparison, what a new formula decision records
            (`decisions.formula_fingerprints`).
        held: The comparisons whose formula decision holds in the run.

    Returns:
        The decisions to write: new ones, and the file's cause and formula
        decisions re-approved (`replaced` names the ones that change id).

    Raises:
        AnswerError: An entry is malformed, repeats an id or an (item,
            cause), takes an id the file has, has a reason that carries what
            `NOTE_REFUSALS` keeps out, names an item the sort does not list,
            an item still in `investigate`, a cell set, a row group no explanation
            decides, or a cause the item lacks, leaves out `cause` on an item
            with several, names a comparison the run has no fingerprints for
            or a formula item whose saved result records no formula for the
            measure or whose decision holds and the entry is not `owner`, or
            has a cause with no words, words 2 explanations share, a decision
            with another call, or `owner` that is not a boolean, is true with
            `domain_owner`, or is true on a missing cut, a missing filter or a
            comparison decision.
    """
    items = {item.get("id"): item for item in loaded.get("items", [])}
    explanations = _explanations_by_cause(list(items.values()))
    taken = {d.id for d in existing}
    held = set(held)
    held_by = {d.comparison: d for d in existing if d.formula and d.comparison in held}
    out: list[dict] = []
    # Each cause's decision as this batch leaves it, by (comparison, side, words).
    decided: dict[tuple, dict] = {}
    ids: set[str] = set()
    seen: set[tuple[str, str]] = set()
    entries: list[tuple[str, dict, bool]] = []
    for i, entry in enumerate(approved):
        if not isinstance(entry, dict):
            raise AnswerError(f"approved entry {i + 1}: must be an object")
        where = f"approved entry {i + 1}"
        entries.append((where, entry, _owner(entry, where)))
    # The owner's entries first: a cause several entries land on is then
    # written with `answer:` and the owner's reason whatever the batch's order.
    entries.sort(key=lambda e: not e[2])
    for where, entry, owner in entries:
        decision_id = _text(entry, "id", where)
        if decision_id in ids:
            raise AnswerError(f"{where}: id {decision_id!r} repeats")
        ids.add(decision_id)
        if "comparison" in entry:
            if owner:
                raise AnswerError(
                    f"{where}: a comparison decision is the analyst's; `owner` "
                    "does not apply"
                )
            out.append(
                _comparison_decision(
                    entry, where, decision_id, loaded, fingerprints, existing, out
                )
            )
            continue
        # Kept as written: an item id carries a workbook caption, and a caption
        # can end in a space ("Grade Level ").
        item_id = _text(entry, "item", where, strip=False)
        if item_id in items:
            item = items[item_id]
        elif (c := item_id.removesuffix(":formula")) != item_id and c in held_by:
            # A holding formula decision quiets its difference, so a sort
            # taken after it lists no item for it; the comparison is enough.
            item = {"id": item_id, "kind": "formula", "comparison": c,
                    "stub": {"comparison": c, "formula": True}}  # fmt: skip
        else:
            raise AnswerError(f"{where}: the sort lists no item {item_id!r}")
        if item.get("suggestion") == "investigate":
            raise AnswerError(
                f"{where}: item {item_id!r} is still in `investigate`; run `explain` "
                "on it (see `explain` in the cube-validation skill), then re-run "
                "`sort`"
            )
        # Kept as written, like `item`: a cause label can end in a caption's space.
        named = _text(entry, "cause", where, required=False, strip=False)
        named = named if named.strip() else ""
        stub = item.get("stub") or {}
        call = _text(entry, "call", where)
        reason = _text(entry, "reason", where)
        # The reason is committed to git, like an owner's note.
        if what := note_refusal(reason):
            raise AnswerError(f"{where}: the reason has {what}; reword it")
        task = _text(entry, "task", where, required=False)
        if owner and call == "domain_owner":
            raise AnswerError(
                f"{where}: `owner` relays the owner's answer, which is a call, "
                "not `domain_owner`"
            )
        if owner and (stub.get("missing_cut") or stub.get("missing_filter")):
            raise AnswerError(
                f"{where}: `owner` does not apply to a missing cut or filter"
            )
        fp: dict[str, str] = {}
        comparison = str(stub.get("comparison") or item.get("comparison") or "")
        # A missing cut or filter covers the view, wherever the sort found it and
        # whatever pile it sits in: no comparison, no fingerprints.
        if stub.get("missing_cut") or stub.get("missing_filter"):
            comparison = ""
        if comparison:
            fp = fingerprints.get(comparison) or {}
            if not (fp.get("cube") and fp.get("dashboard")):
                raise AnswerError(
                    f"{where}: the run has no fingerprints for {comparison!r}"
                )
            fp = {"cube": fp["cube"], "dashboard": fp["dashboard"]}

        if item.get("kind") == "cells" or stub.get("cells"):
            raise AnswerError(
                f"{where}: item {item_id!r} is a cell set; a cell set takes no "
                "decision, since `sort` closes it once every group in its cells "
                "is decided"
            )
        if item.get("kind") == "group" and not sort.decidable(item):
            raise AnswerError(
                f"{where}: item {item_id!r} is a row group no explanation decides; a "
                "row group is decided only on an explained cause"
            )
        if not sort.decidable(item):
            if (item_id, "") in seen:
                raise AnswerError(f"{where}: item {item_id!r} is approved twice")
            seen.add((item_id, ""))
            # One formula decision per comparison: a re-approval rewrites it.
            was = (
                next(
                    (d for d in existing if d.formula and d.comparison == comparison),
                    None,
                )
                if stub.get("formula")
                else None
            )
            # A decision that holds is rewritten only on the owner's relayed
            # call, as a holding cause decision is.
            if was is not None and comparison in held_by and not owner:
                raise AnswerError(
                    f"{where}: the formula difference of {comparison!r} is already "
                    f'decided by {was.id!r}; add `"owner": true` to record the '
                    "owner's answer on it"
                )
            if was is not None and call != "domain_owner":
                decision_id = was.id
            elif decision_id in taken:
                raise AnswerError(
                    f"{where}: decisions already has {decision_id!r}; pick a new id"
                )
            decision: dict = {"id": decision_id}
            decision.update({k: stub[k] for k in _STUB_KEYS if k in stub})
            decision["call"], decision["reason"] = call, reason
            if task:
                decision["task"] = task
            if owner:
                decision["answer"] = call
            if stub.get("formula"):
                if not (recorded := (formulas or {}).get(comparison)):
                    raise AnswerError(
                        f"{where}: the saved result of {comparison!r} records no "
                        f"formula for the measure; run `compare --comparison "
                        f"{comparison}`, then sort"
                    )
                decision["fingerprints"] = dict(recorded)
            elif fp:
                decision["fingerprints"] = fp
            out.append(decision)
            continue

        explanation = item["explanation"].get("fingerprint", "")
        causes = item["cause"]
        if named:
            causes = [
                c
                for c in causes
                if mask_digits(c.get("label") or "") == mask_digits(named)
            ]
            if not causes:
                raise AnswerError(f"{where}: item {item_id!r} has no cause {named!r}")
        elif len(causes) > 1:
            raise AnswerError(
                f"{where}: item {item_id!r} has {len(causes)} causes; approve each "
                "in its own entry, naming its words in `cause`"
            )
        new = 0
        for c in causes:
            side, label = c.get("side", ""), mask_digits(c.get("label") or "")
            if (item_id, f"{side}: {label}") in seen:
                raise AnswerError(f"{where}: item {item_id!r} is approved twice")
            seen.add((item_id, f"{side}: {label}"))
            if not label.strip():
                raise AnswerError(
                    f"{where}: item {item_id!r} has a cause with no words"
                )
            # A decision made on an earlier version that gave this cause the
            # same rows still holds (`explain.unchanged_causes`).
            same = tuple(c.get("unchanged") or ())
            key = (comparison, side, label)
            if len(explanations.get(key, ())) > 1:
                raise AnswerError(
                    f"{where}: {len(explanations[key])} explanation files name the {side} "
                    f"cause {label!r}; give each its own words"
                )
            target = decided.get(key)
            if target is None:
                found = sort.cause_decision(existing, comparison, side, label)
                if (
                    found is not None
                    and not owner
                    and cause_state(found, explanation, same) == "holds"
                ):
                    target = decided[key] = _file_cause(found)
                else:
                    # A decision that no longer holds, or one the owner's
                    # relayed call replaces, is re-approved on the current
                    # explanation: the old answer and task do not carry over.
                    # It keeps its id unless the new call asks the owner again.
                    new_id = found.id if found and call != "domain_owner" else ""
                    if not new_id:
                        new += 1
                        new_id = decision_id if new == 1 else f"{decision_id}-{new}"
                        if new_id in taken or any(d["id"] == new_id for d in out):
                            raise AnswerError(
                                f"{where}: decisions already has {new_id!r}; "
                                "pick a new id"
                            )
                    target = decided[key] = {
                        "id": new_id,
                        "comparison": comparison,
                        "cause": {"side": side, "label": label},
                        "call": call,
                        "reason": reason,
                        **({"task": task} if task else {}),
                        **({"answer": call} if owner else {}),
                        "fingerprints": {"explanation": explanation},
                    }
                    out.append(target)
            if target["call"] != call:
                raise AnswerError(
                    f"{where}: the {side} cause {label!r} is decided "
                    f"{target['call']} in {target['id']!r}, not {call}"
                )
            elif target["fingerprints"].get("explanation") not in (explanation, *same):
                raise AnswerError(
                    f"{where}: {target['id']!r} was approved on another version of "
                    "the explanation; re-run `sort`"
                )
    return out


def replaced(decisions: list[dict], existing: Iterable[Decision]) -> dict[str, str]:
    """The id each written decision takes the place of, for `write_decision`.

    A decision whose id the file lacks, on a cause or formula an existing
    decision already names, replaces that decision.

    Args:
        decisions: What `approved_decisions` returned.
        existing: The file's decisions.

    Returns:
        New id to the id it replaces; a decision that keeps its id is left out.
    """
    existing = list(existing)
    ids = {d.id for d in existing}
    out: dict[str, str] = {}
    for d in decisions:
        if d["id"] in ids:
            continue
        if cause := d.get("cause"):
            old = sort.cause_decision(
                existing, d["comparison"], cause["side"], cause["label"]
            )
        elif d.get("formula"):
            old = next(
                (e for e in existing if e.formula and e.comparison == d["comparison"]),
                None,
            )
        else:
            old = None
        if old is not None:
            out[d["id"]] = old.id
    return out


def written_line(
    decision: dict, existing: Iterable[Decision], swaps: dict[str, str]
) -> str:
    """What `decide` prints for one written decision.

    Args:
        decision: A decision `approved_decisions` returned.
        existing: The file's decisions, as read before the write.
        swaps: What `replaced` returned.

    Returns:
        `wrote <id> (<call>)`, or `re-approved <id> (<call>)` (`re-approved
        <old id> as <id> (<call>)` when the id changed), with
        `; it held the owner's answer (<answer>)` when the decision it
        rewrote had one.
    """
    by_id = {d.id: d for d in existing}
    new_id: str = decision["id"]
    old_id = swaps.get(new_id, new_id)
    old = by_id.get(old_id)
    call = decision["call"]
    if old is None:
        return f"wrote {decision['id']} ({call})"
    named = old_id if old_id == decision["id"] else f"{old_id} as {decision['id']}"
    line = f"re-approved {named} ({call})"
    if old.answer:
        line += f"; it held the owner's answer ({old.answer})"
    return line
