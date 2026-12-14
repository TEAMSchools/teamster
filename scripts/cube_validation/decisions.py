"""Apply recorded decisions to the differences a run finds.

A `group` or comparison decision quiets what it names only while the SQL on
both sides is the SQL it was made against. A `group` decision names its groups
by one column's value. A `formula` decision names its comparison's formula
difference and holds while Cube's measure, the sheet's formula and the
comparison's `definitions:` are as it recorded and the run shows no kind of
difference it did not cover (`formula_state`); one saved without `kinds` holds
while the SQL does. A `cause` decision names an explained
cause, never a group, and holds on its explanation alone, so changed SQL never
re-opens it: the latest sort, which re-runs every stored explanation, says which
items it decides (`sort.mark_decided`), so `apply` only checks that the decision
records an explanation. A comparison decision (`all_groups`) names every row group of its
comparison that no `group` decision claims, and never cells. Pure: no I/O.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field

from .config import FORMULA_KINDS, KIND_NAMES, MATCHED_ONLY, Comparison, Decision
from .reconcile import CellDiff, Gap, Group

NO_EXPLANATION = "it records no explanation"
SQL_CHANGED = "the SQL changed"
NOT_IN_RUN = "its comparison is not in the run; compare it"


@dataclass
class Applied:
    open: list[Group] = field(default_factory=list)
    quiet: list[tuple[Decision, Group]] = field(default_factory=list)
    reconfirm: list[Decision] = field(default_factory=list)
    # Decision id to why it reads re-confirm.
    reconfirm_why: dict[str, str] = field(default_factory=dict)
    no_longer_needed: list[Decision] = field(default_factory=list)
    # A decision some of whose values match no group, with those values.
    partly_stale: list[tuple[Decision, list[str]]] = field(default_factory=list)
    open_gaps: list[Gap] = field(default_factory=list)
    quiet_gaps: list[tuple[Decision, Gap]] = field(default_factory=list)
    open_cells: list[CellDiff] = field(default_factory=list)
    quiet_cells: list[tuple[Decision, CellDiff]] = field(default_factory=list)
    # Cause decisions that record an explanation; the sort says what they cover.
    causes: list[Decision] = field(default_factory=list)
    # Decisions on a comparison that is off: kept as written, not applied, never
    # listed to re-confirm. They act again when the comparison is turned on.
    off: list[Decision] = field(default_factory=list)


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


def sql_fingerprint(sql: str) -> str:
    """Hash SQL so cosmetic edits do not change it.

    Args:
        sql: A query.

    Returns:
        The sha256 hex digest of the query with comments removed, whitespace
        collapsed, and everything outside single-quoted literals lower-cased.
    """
    return hashlib.sha256(_normalize(sql).encode()).hexdigest()


def decisions_fingerprint(decisions: list[Decision]) -> str:
    """Hash a validation file's `decisions:` block as it was parsed.

    Comments and layout do not change it; any key or value does, except
    `task`, which is filled in once the approval subtask exists. `all_groups` is
    left out where false, so a file with no comparison decision hashes as it
    did before the key existed.

    Args:
        decisions: The file's decisions, in file order.

    Returns:
        The sha256 hex digest of the decisions as sorted-key JSON.
    """

    def fields(d: Decision) -> dict:
        out = {**dataclasses.asdict(d), "task": None}
        if not d.all_groups:
            del out["all_groups"]
        return out

    text = json.dumps([fields(d) for d in decisions], sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def kind_counts(diff: CellDiff) -> dict[str, int]:
    """Count a formula diff's cells by kind of difference, leaving out a kind at 0.

    Args:
        diff: A comparison's formula difference.

    Returns:
        `all_rows_matched` (cells whose rows all matched) and
        `not_all_rows_matched` (cells the formula check filed, which hold
        unmatched rows too).
    """
    filed = diff.matched_only
    counts = {KIND_NAMES[0]: sum(diff.counts.values()) - filed, KIND_NAMES[1]: filed}
    return {k: n for k, n in counts.items() if n}


def definitions_digest(definitions: dict[str, str]) -> str:
    """Hash a comparison's `definitions:`; empty text when it has none."""
    if not definitions:
        return ""
    return hashlib.sha256(json.dumps(definitions, sort_keys=True).encode()).hexdigest()


def formula_current(
    comparisons: Iterable[Comparison], measures: dict[str, str]
) -> dict[str, dict[str, str]]:
    """Each comparison's current formulas, as `apply` takes them.

    Args:
        comparisons: The view's comparisons.
        measures: Cube's measure fingerprint per comparison id.

    Returns:
        Per comparison id, its `measure`, its `sheet` (the rebuild check's
        fingerprint) and its `definitions` digest; a key with no value is
        left out.
    """
    out: dict[str, dict[str, str]] = {}
    for c in comparisons:
        check = c.rebuild_check
        values = {
            "measure": measures.get(c.id, ""),
            "sheet": check.fingerprint if check else "",
            "definitions": definitions_digest(c.definitions),
        }
        out[c.id] = {k: v for k, v in values.items() if v}
    return out


def formula_fingerprints(diff: CellDiff, current: dict[str, str]) -> dict[str, str]:
    """What `decide` records for a formula decision; empty without both formulas."""
    if not current.get("measure") or not current.get("sheet"):
        return {}
    return {FORMULA_KINDS: ",".join(sorted(kind_counts(diff))), **current}


def formula_state(
    d: Decision, diff: CellDiff, sql: dict[str, str], current: dict[str, str]
) -> str:
    """Why a formula decision no longer holds, or empty text when it does.

    Args:
        d: A formula decision.
        diff: Its comparison's formula difference in this run.
        sql: The comparison's current `{cube, dashboard}` SQL fingerprints.
        current: The comparison's current `{measure, sheet, definitions}`.

    Returns:
        The reason to re-confirm. A decision with `kinds` is judged by the
        formulas and `definitions:`, an old-rule one by the SQL; both by the
        kinds of difference the run shows.
    """
    recorded = d.fingerprints.get(FORMULA_KINDS)
    if recorded is not None:
        if not current.get("measure"):
            return (
                "the saved result records no formula for the measure; run "
                f"`compare --comparison {d.comparison}`"
            )
        if d.fingerprints.get("measure") != current["measure"]:
            return "Cube's formula for the measure changed"
        if not current.get("sheet"):
            return (
                "the comparison has no rebuild check; run "
                f"`rebuild-sheet --comparison {d.comparison}`"
            )
        if d.fingerprints.get("sheet") != current.get("sheet"):
            return "the sheet's formula changed"
        # A decision made before the comparison had `definitions:` is not
        # checked on them: the runbook has the analyst write them for the
        # owner after deciding, and that must not re-open the decision.
        if (words := d.fingerprints.get("definitions")) and words != current.get(
            "definitions"
        ):
            return "the comparison's definitions changed"
        covered = set(recorded.split(","))
    else:
        if any(
            not d.fingerprints.get(s) or d.fingerprints[s] != sql.get(s)
            for s in ("cube", "dashboard")
        ):
            return SQL_CHANGED
        both = int(d.fingerprints.get(MATCHED_ONLY) or 0) > 0
        covered = set(KIND_NAMES) if both else {KIND_NAMES[0]}
    if new := set(kind_counts(diff)) - covered:
        return f"the difference is now of a kind it did not cover ({','.join(sorted(new))})"
    return ""


def cause_state(
    d: Decision,
    explanation: str,
    unchanged: Iterable[str] = (),
) -> str:
    """Whether a cause decision still holds for an item explained by `explanation`.

    Args:
        d: A cause decision.
        explanation: The fingerprint of the stored explanation the item's cause
            rests on.
        unchanged: The earlier explanation fingerprints under which the cause
            gave the same rows (the cause's `unchanged` in the sort): a
            decision made on one still holds.

    Returns:
        `holds` or `explanation` (the explanation changed the cause's rows
        since the decision, or the decision records none). SQL never decides it.
    """
    made_on = d.fingerprints.get("explanation")
    if not made_on or (made_on != explanation and made_on not in set(unchanged)):
        return "explanation"
    return "holds"


def group_text(value: object) -> str:
    """A decision value as group text: `None` reads as empty, as NULL does."""
    return "" if value is None else str(value)


def _names(d: Decision, g: Group) -> bool:
    """A `group` decision's column holds one of its values in `g`."""
    values = {group_text(v) for v in d.group.get("values") or []}
    return g.value_of(d.group.get("column") or "") in values


def _gap_of(decision: Decision) -> tuple[str, str] | None:
    if decision.missing_cut:
        return "cut", decision.missing_cut
    if decision.missing_filter:
        return "filter", decision.missing_filter
    return None


def apply(
    decisions: list[Decision],
    groups: list[Group],
    fingerprints: dict[str, dict[str, str]],
    gaps: list[Gap] | tuple[Gap, ...] = (),
    cell_diffs: list[CellDiff] | tuple[CellDiff, ...] = (),
    formulas: dict[str, dict[str, str]] | None = None,
    off: Collection[str] = (),
) -> Applied:
    """Sort groups and decisions by what the recorded decisions still cover.

    Args:
        decisions: The recorded decisions.
        groups: The groups of differences this run found.
        fingerprints: Current SQL fingerprints per comparison id, as
            `{"cube": ..., "dashboard": ...}`.
        gaps: Sheet fields with no Cube member. A decision naming one by kind
            and field quiets it; it carries no fingerprints, because a re-run of
            `rebuild-sheet` rewrites the list it matches.
        cell_diffs: Each comparison's differing cells. A `formula` decision
            quiets its comparison's `formula` diff while `formula_state` finds
            nothing to re-confirm. No decision quiets a `cells` diff, which
            coverage closes.
        formulas: Each comparison's current `{measure, sheet, definitions}`
            (`formula_current`); none reads as empty.
        off: The ids of the comparisons with `confirmed: false`. No `compare`
            can run one, so a decision naming one is kept in `Applied.off`
            and nothing else happens to it.

    Returns:
        Groups still open or quieted, decisions to reconfirm because the SQL
        or a formula decision's basis changed (their groups or diff stay
        open), decisions matching no group, and decisions only some of
        whose values match a group, with the values that match none. The
        values that do match stay quiet.

    A comparison decision (`all_groups`) quiets, while both fingerprints
    hold, every group of its comparison no `group` decision names, stale or
    not (a stale one's groups stay open until it is re-confirmed); with none
    left it is no longer needed.

    Raises:
        ValueError: Two decisions claim the same group, the same
            comparison's formula difference, or (2 comparison decisions)
            the same comparison's row groups.
    """
    applied = Applied()
    claimed: dict[int, Decision] = {}
    gap_claims: dict[tuple[str, str], Decision] = {}
    formula_claims: dict[str, Decision] = {}
    # After every `group` decision, so each keeps its groups.
    whole: list[Decision] = []

    for decision in decisions:
        if decision.comparison and decision.comparison in off:
            applied.off.append(decision)
            continue
        if decision.all_groups:
            whole.append(decision)
            continue
        if decision.cause:
            # The sort judges the explanation itself; here only a missing one fails.
            if decision.fingerprints.get("explanation"):
                applied.causes.append(decision)
            else:
                applied.reconfirm.append(decision)
                applied.reconfirm_why[decision.id] = NO_EXPLANATION
            continue
        if (named := _gap_of(decision)) is not None:
            gap = next((g for g in gaps if (g.kind, g.field) == named), None)
            if gap is None:
                applied.no_longer_needed.append(decision)
                continue
            if named in gap_claims:
                raise ValueError(
                    f"decisions {gap_claims[named].id!r} and {decision.id!r} both "
                    f"claim missing {named[0]} {named[1]!r}"
                )
            gap_claims[named] = decision
            applied.quiet_gaps.append((decision, gap))
            continue
        if decision.formula:
            # Refused whatever this run holds (stale SQL, no formula cells),
            # so a file never keeps 2 claims a later run would refuse.
            if decision.comparison in formula_claims:
                raise ValueError(
                    f"decisions {formula_claims[decision.comparison].id!r} and "
                    f"{decision.id!r} both claim the formula difference of "
                    f"{decision.comparison!r}"
                )
            formula_claims[decision.comparison] = decision
        if decision.formula:
            sql = fingerprints.get(decision.comparison)
            if not sql:
                applied.reconfirm.append(decision)
                applied.reconfirm_why[decision.id] = NOT_IN_RUN
                continue
            diff = next(
                (
                    d
                    for d in cell_diffs
                    if d.comparison_id == decision.comparison and d.kind == "formula"
                ),
                None,
            )
            if diff is None:
                applied.no_longer_needed.append(decision)
                continue
            current = (formulas or {}).get(decision.comparison, {})
            if why := formula_state(decision, diff, sql, current):
                applied.reconfirm.append(decision)
                applied.reconfirm_why[decision.id] = why
                continue
            applied.quiet_cells.append((decision, diff))
            continue

        current = fingerprints.get(decision.comparison) or {}
        if any(
            not decision.fingerprints.get(side)
            or not current.get(side)
            or decision.fingerprints[side] != current[side]
            for side in ("cube", "dashboard")
        ):
            applied.reconfirm.append(decision)
            applied.reconfirm_why[decision.id] = SQL_CHANGED if current else NOT_IN_RUN
            continue

        column = decision.group.get("column")
        # A group's value is text; YAML reads an unquoted `9` as an int.
        values = list(
            dict.fromkeys(group_text(v) for v in decision.group.get("values") or [])
        )
        # A decision on one column covers every row with that value, whatever
        # its other group-by columns hold.
        matched = [
            i
            for i, g in enumerate(groups)
            if g.comparison_id == decision.comparison
            and g.value_of(column or "") in values
        ]
        if not matched:
            applied.no_longer_needed.append(decision)
            continue
        for i in matched:
            if i in claimed:
                where = ", ".join(f"{k}={v!r}" for k, v in groups[i].dims)
                raise ValueError(
                    f"decisions {claimed[i].id!r} and {decision.id!r} both "
                    f"claim group {where or 'with no group-by'} "
                    f"in comparison {decision.comparison!r}"
                )
            claimed[i] = decision
            applied.quiet.append((decision, groups[i]))
        found = {groups[i].value_of(column or "") for i in matched}
        if missing := [v for v in values if v not in found]:
            applied.partly_stale.append((decision, missing))

    whole_claims: dict[str, Decision] = {}
    for decision in whole:
        # Refused whatever this run holds, like 2 formula decisions.
        if decision.comparison in whole_claims:
            raise ValueError(
                f"decisions {whole_claims[decision.comparison].id!r} and "
                f"{decision.id!r} both claim every open row group of "
                f"{decision.comparison!r}"
            )
        whole_claims[decision.comparison] = decision
        current = fingerprints.get(decision.comparison) or {}
        if any(
            not decision.fingerprints.get(side)
            or not current.get(side)
            or decision.fingerprints[side] != current[side]
            for side in ("cube", "dashboard")
        ):
            applied.reconfirm.append(decision)
            applied.reconfirm_why[decision.id] = SQL_CHANGED if current else NOT_IN_RUN
            continue
        # A group a `group` decision names stays that decision's, stale or
        # not: open until it is re-confirmed, never this decision's call.
        named = [
            d
            for d in decisions
            if d.group and not d.cause and d.comparison == decision.comparison
        ]
        matched = [
            i
            for i, g in enumerate(groups)
            if g.comparison_id == decision.comparison
            and i not in claimed
            and not any(_names(d, g) for d in named)
        ]
        if not matched:
            applied.no_longer_needed.append(decision)
            continue
        for i in matched:
            claimed[i] = decision
            applied.quiet.append((decision, groups[i]))

    applied.open = [g for i, g in enumerate(groups) if i not in claimed]
    applied.open_gaps = [g for g in gaps if (g.kind, g.field) not in gap_claims]
    quiet = {id(d) for _, d in applied.quiet_cells}
    applied.open_cells = [d for d in cell_diffs if id(d) not in quiet]
    return applied
