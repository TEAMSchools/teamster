"""Render a validation run as a local result and as an owner-review comment.

The local result stays on the analyst's machine and shows every value. The
owner-review comment goes to GitHub, which is permanent: it carries only the groups a
domain owner must judge, masks every count under 10, and prints a group's
value only for a reviewed reference column. A decision's `reason` is free text:
the group's values and long digit runs are stripped, but a name is not caught,
so the analyst approves the draft before it posts. Pure apart from
`save_local`.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .config import (
    ANSWER_CALLS,
    CALL_LABELS,
    NOTE_PURPOSE,
    NOTE_WAITING,
    OFF_PURPOSE_HEADING,
    OFF_UNRECORDED_HEADING,
    OFF_WAITING_HEADING,
    SEPARATED_DIGITS,
    Decision,
)
from .decisions import Applied
from .moment import Build
from .reconcile import Gap, Group

CACHE_ROOT = Path.home() / ".cache" / "cube-validation"
MASK_BELOW = 10
# Reviewed columns whose values name no person (reference data, tier 6 of
# `.claude/rules/ferpa-pii.md`), under the names the Cube views expose them by:
# a view that joins a cube unprefixed (`.claude/rules/cube-authoring.md`) uses
# the bare name. The owner-review comment shows no other column's values, and shows
# these only for a group or cell of 10+ students. A course or section name can
# single out a small group, so none is listed; a subject or module code names
# what was taught or tested, never who.
# Add a new reference column here only after it has been reviewed.
_SHOWN_COLUMNS = frozenset(
    {
        "regions_region_name",
        "region_name",
        "locations_location_name",
        "locations_abbreviation",
        "school_abbreviation",
        "abbreviation",
        "region",
        "grade_level",
        "academic_year",
        "dates_academic_year",
        "academic_subject",
        "module_code",
        # Its values are the config's column names, never a person's data.
        "dashboard_filter",
    }
)


def is_identifier(column: str) -> bool:
    """True for every column not on the reviewed list, so unknowns fail closed."""
    return column not in _SHOWN_COLUMNS


@dataclass
class MeasureResult:
    measure: str
    verdict: str
    cells: dict[str, int] = field(default_factory=dict)
    open_groups: int = 0
    # Missing cuts and filters still to sort on this measure's sheets.
    open_gaps: int = 0
    # Comparisons whose differing cells are still to sort.
    open_cells: int = 0


@dataclass
class RunResult:
    view: str
    moment: Build
    measures: list[MeasureResult]
    applied: Applied
    live_sources: list[str] = field(default_factory=list)
    changed_dims: list[str] = field(default_factory=list)
    scopes: list[str] = field(default_factory=list)
    cost_usd: float = 0.0
    # Comparison id to its rebuild check's `matched_at`.
    rebuild_checks: dict[str, str] = field(default_factory=dict)
    browser_cuts: list[str] = field(default_factory=list)
    # Total rows the rebuild checks' exports showed but no check compared.
    totals: list[str] = field(default_factory=list)
    # Comparison id to the reshape its rebuild copy carried (`dropped ...;
    # added ...`): that check covers the reshaped grain, not the sheet's own.
    reshaped: dict[str, str] = field(default_factory=dict)
    clauses: dict[str, list[str]] = field(default_factory=dict)
    fingerprints: dict[str, dict[str, str]] = field(default_factory=dict)
    # Comparison id to the Cube measure's own fingerprint.
    measure_fingerprints: dict[str, str] = field(default_factory=dict)
    # The `decisions:` block the run applied; `ask-owner` refuses a changed one.
    decisions_fingerprint: str = ""
    # Comparisons whose rebuild check predates missing cuts and filters.
    gaps_unknown: list[str] = field(default_factory=list)
    # Each comparison's `dashboard_filters`, as the SQL the dashboard side ran.
    dashboard_filters: list[str] = field(default_factory=list)
    # What the result was compared against: the Cube server's host and the
    # `dataset.table` fact, so an analyst can say so in a PR description.
    cube_host: str = ""
    fact: str = ""
    # The `local_main.Source` (`commit`, `tree`) of the Cube source a
    # `--local-main` run served; None for a run against a deployed Cube.
    cube_source: dict | None = None
    # The `also_facts` the run read; None for a run saved before runs recorded
    # them, which `verdicts` never writes from.
    also_facts: list[str] | None = None
    # What an owner's hand check needs, kept in run.json and never printed:
    # each cell that neither passes nor is dashboard-filtered (`comparison`,
    # `cut`, `key`, `dims` as Cube name and value pairs, `dashboard`, `cube`,
    # `n_students`, None without `rows`), and per comparison and cut label
    # the [dashboard, Cube] SQL the run executed and each one's dry-run USD.
    diff_cells: list[dict] = field(default_factory=list)
    cell_sql: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    cell_sql_usd: dict[str, dict[str, list[float]]] = field(default_factory=dict)
    # Each comparison's latest result is kept at its own moment (`latest`):
    # per composed comparison, the moment its rows were read and its
    # `latest.entry_fingerprint` then. `moment` stays this compare process's
    # build, which names its folder and its cost. `missing` lists the
    # confirmed comparisons with no result yet.
    moments: dict[str, Build] = field(default_factory=dict)
    entries: dict[str, str] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    # The comparisons this compare process skipped, each `{comparison, why}`
    # (`pipeline.Skip`); each keeps its latest result from before.
    skipped: list[dict] = field(default_factory=list)
    # Comparison id to `{reason, task}` for each comparison with `confirmed:
    # false`, from the file as the run (or `reapply`) read it; empty strings
    # when it carries no `why_off:`. A run saved before the key reads as empty.
    off_comparisons: dict[str, dict[str, str]] = field(default_factory=dict)
    # The validation file's name, which keys the run's folder; `view` stays
    # the Cube view. Empty reads as the view.
    key: str = ""

    def __post_init__(self) -> None:
        self.key = self.key or self.view

    def moment_of(self, comparison_id: str) -> Build:
        """The moment the comparison's rows were read: its own, or the run's
        for a run saved before each comparison kept one."""
        return self.moments.get(comparison_id, self.moment)


def mask(n: int) -> str:
    """Hide a count too small to publish.

    Args:
        n: A count of rows or students.

    Returns:
        `<` and `MASK_BELOW` (`<10`) when `n` is under `MASK_BELOW`, else the
        digits. The only place the label is built, so raising `MASK_BELOW`
        moves every mask and its label together.
    """
    return f"<{MASK_BELOW}" if n < MASK_BELOW else str(n)


SUPPRESSED = "masked"


def suppress(total: int, parts: list[int]) -> tuple[str, list[str]]:
    """Mask a total and its parts so no small part can be worked out.

    Each part under `MASK_BELOW` reads `<10`. The masked parts must hold
    `MASK_BELOW` or more together and include at least one `masked` part with
    no upper bound: `<10` parts alone are pinned by their sum (18 over two
    `<10` parts is 9 and 9). Until both hold, the next-smallest shown part
    reads `masked` too.

    The total is exact only when every part is: beside any hidden part it
    reads `10+` (`<10` under `MASK_BELOW`). A `masked` part is at least
    `MASK_BELOW` and a `<10` part at least 1, so an exact total less the
    shown parts can equal those floors and pin every hidden one (11 beside
    `masked` and `<10` is 10 and 1). Every posted total built from masked
    parts goes through here (`shown_counts`), so none can.

    Returns:
        The total's text and each part's, in order.
    """
    hidden = {i for i, n in enumerate(parts) if n < MASK_BELOW}
    shown = sorted(
        (i for i in range(len(parts)) if i not in hidden), key=parts.__getitem__
    )
    extra: set[int] = set()
    while (
        hidden
        and shown
        and (not extra or sum(parts[i] for i in hidden | extra) < MASK_BELOW)
    ):
        extra.add(shown.pop(0))
    texts = [
        mask(n) if i in hidden else SUPPRESSED if i in extra else str(n)
        for i, n in enumerate(parts)
    ]
    if hidden:
        return bounded(total), texts
    return mask(total), texts


def bounded(n: int) -> str:
    """A count posted as a bound: `10+`, or `<10` under `MASK_BELOW`. For a
    total beside a hidden part, and every count an owner question posts."""
    return f"{MASK_BELOW}+" if n >= MASK_BELOW else mask(n)


def shown_counts(total: int, parts: list[int], posted: bool) -> tuple[str, list[str]]:
    """A total and its parts as text: masked only where the text is posted.

    Text bound for GitHub or a commit (the owner-review comment, decision YAML, the
    run report the runbook posts) goes through `suppress`. The terminal and
    the local cache show exact counts.
    """
    if posted:
        return suppress(total, parts)
    return str(total), [str(n) for n in parts]


def _bullets(items: list[str], empty: str = "None.") -> list[str]:
    return [f"- {i}" for i in items] if items else [empty]


def _decision_line(d: Decision) -> str:
    if d.cause:
        return (
            f"`{d.id}` ({d.comparison}, {d.cause.get('side')} cause "
            f"`{_clean(str(d.cause.get('label')))}`, {d.call}): {d.reason}"
        )
    if d.missing_cut or d.missing_filter:
        kind, name = (
            ("cut", d.missing_cut) if d.missing_cut else ("filter", d.missing_filter)
        )
        return f"`{d.id}` (missing {kind} `{name}`, {d.call}): {d.reason}"
    if d.formula:
        return f"`{d.id}` ({d.comparison} formula, {d.call}): {d.reason}"
    if d.all_groups:
        return f"`{d.id}` ({d.comparison} every open row group, {d.call}): {d.reason}"
    return f"`{d.id}` ({d.comparison}, {d.call}): {d.reason}"


def untasked(decisions) -> list[str]:
    """Ids of domain-owner decisions whose task (the approval subtask) is unset."""
    return list(
        dict.fromkeys(
            d.id for d in decisions if d.call == "domain_owner" and not d.task
        )
    )


CELL_WORDS = {
    "differs": "differ",
    "cube_only": "Cube only",
    "dashboard_only": "dashboard only",
}


def gap_line(g: Gap) -> str:
    kind = "filter, set to chosen values, not All" if g.restricting else g.kind
    return (
        f"`{_clean(g.field)}` ({kind}) on {', '.join(g.sheets)}: Cube has no "
        f"member; {', '.join(g.comparisons)}"
    )


def _reconfirm_line(applied, d):
    """A decision to approve again: why it re-opened, and the owner's answer it holds.

    A cause decision whose explanation moved is not listed here: its note
    opens its item's evidence in `sort`.
    """
    line = _decision_line(d)
    why = applied.reconfirm_why.get(d.id)
    if why:
        line += f"; re-confirm: {why}"
    if d.answer:
        line += f"; holds the owner's answer ({d.answer})"
    return line


def _off_lines(run: RunResult) -> list[str]:
    """The `## Comparisons off` section: 3 groups, each comparison with the
    decisions kept on it."""
    kept: dict[str, list[str]] = {}
    for d in run.applied.off:
        kept.setdefault(d.comparison, []).append(d.id)
    groups: dict[str, list[str]] = {"purpose": [], "waiting": [], "unrecorded": []}
    for cid, off in sorted(run.off_comparisons.items()):
        ids = kept.get(cid)
        tail = f" (decisions kept: {', '.join(ids)})" if ids else ""
        if not off.get("reason"):
            groups["unrecorded"].append(f"{cid}{tail}")
        elif off.get("task"):
            groups["waiting"].append(f"{cid}: {off['task']}: {off['reason']}{tail}")
        else:
            groups["purpose"].append(f"{cid}: {off['reason']}{tail}")
    out = ["", "## Comparisons off", ""]
    for heading, key in (
        (OFF_PURPOSE_HEADING, "purpose"),
        (OFF_WAITING_HEADING, "waiting"),
        (OFF_UNRECORDED_HEADING, "unrecorded"),
    ):
        out += [heading, *_bullets(groups[key])]
    return out


def off_notes(
    off: dict[str, dict[str, dict[str, str]]], names: dict[str, str]
) -> list[str]:
    """One note per off comparison that records a reason, for the review's Notes.

    Args:
        off: Per validation file's key, each off comparison's `{reason, task}`
            (`config.off_comparisons`). One with no reason is left out: it is
            named on stderr, never in the body.
        names: Each key's view, with the key when 2 files share that view.
    """
    out = []
    for key, comparisons in sorted(off.items()):
        for cid, why in sorted(comparisons.items()):
            if not why.get("reason"):
                continue
            reason = safe_reason(why["reason"], [])
            where = {
                "id": cid,
                "view": names.get(key, key),
                "file": _file_note(key, names),
                "reason": reason,
            }
            out.append(
                NOTE_WAITING.format(task=why["task"], **where)
                if why.get("task")
                else NOTE_PURPOSE.format(**where)
            )
    return out


def render_local(run: RunResult) -> str:
    """Render the full result for the analyst's terminal and cache.

    Args:
        run: One view's validation run.

    Returns:
        Markdown with the sections in the order the analyst reads them. Counts
        and values are not masked.
    """
    out = [f"# Validation result: {run.view}", ""]
    moments = set(run.moments.values()) or {run.moment}
    if len(moments) == 1:
        (one,) = moments
        out.append(f"Moment: {_span(one)}, job `{one.job_id}`.")
    else:
        out += _moment_lines(run.moments)
    if run.missing:
        out += ["", f"Not compared yet: {', '.join(run.missing)}."]
    if run.skipped:
        skips = "; ".join(f"{s['comparison']} ({s['why']})" for s in run.skipped)
        out += ["", f"Skipped this run, each keeping its latest result: {skips}."]
    out += ["", f"Cube: {run.cube_host}", "", f"Fact: {run.fact}"]

    out += ["", "## Measures", ""]
    for m in run.measures:
        cells = ", ".join(f"{k} {v}" for k, v in sorted(m.cells.items()))
        line = f"- `{m.measure}`: {m.verdict}"
        line = f"{line} ({cells})" if cells else line
        # Any open item makes the verdict `differs` (`pipeline.verdict`); each
        # kind is named with its count so the reader knows what to sort.
        if m.open_groups:
            plural = "group" if m.open_groups == 1 else "groups"
            line += f"; {m.open_groups} open row {plural} to sort"
        if m.open_gaps:
            plural = "cut or filter" if m.open_gaps == 1 else "cuts or filters"
            line += f"; {m.open_gaps} missing {plural} to sort"
        if m.open_cells:
            plural = "comparison" if m.open_cells == 1 else "comparisons"
            line += f"; cell differences to sort in {m.open_cells} {plural}"
        out.append(line)

    out += ["", "## Sort", ""]
    to_sort = []
    for g in run.applied.open:
        line = (
            f"{name_group(g, lambda _column, value: value)} in {g.comparison_id} "
            f"({g.bucket}): {g.n_rows} rows, {g.n_students} students"
        )
        for clause in run.clauses.get(g.comparison_id, []):
            line += f"; clause: `{clause}`"
        to_sort.append(line)
    out += _bullets(to_sort, "No open groups.")

    # A dashboard cut or filter Cube cannot make: sorted like a row group.
    out += ["", "## Missing cuts and filters", ""]
    out += _bullets(
        [gap_line(g) for g in run.applied.open_gaps] + run.gaps_unknown,
        "None open.",
    )

    # Cells that differ, with what the tool can see that may explain them.
    out += ["", "## Cell differences", ""]
    if not run.applied.open_cells:
        out.append("None open.")
    for diff in run.applied.open_cells:
        counts = ", ".join(
            f"{n} {CELL_WORDS.get(verdict, verdict)}"
            for verdict, n in diff.counts.items()
        )
        what = " formula difference" if diff.kind == "formula" else ""
        out.append(f"- {diff.comparison_id}{what}: {counts}")
        out += [f"  - {cause}" for cause in diff.causes]

    out += ["", "## Decisions", "", "Applied:"]
    # A comparison decision closes many groups; it is listed once, with how many.
    closes = Counter(d.id for d, _ in run.applied.quiet if d.all_groups)
    whole = {d.id: d for d, _ in run.applied.quiet if d.all_groups}
    out += _bullets(
        [
            f"{_decision_line(d)} ({closes[i]} row "
            f"{'group' if closes[i] == 1 else 'groups'})"
            for i, d in whole.items()
        ]
        + [_decision_line(d) for d, _ in run.applied.quiet if not d.all_groups]
        # A cause decision quiets many groups; it is listed once.
        # The latest sort says which groups a cause decision decides.
        + [_decision_line(d) for d in run.applied.causes]
        + [_decision_line(d) for d, _ in run.applied.quiet_gaps]
        + [_decision_line(d) for d, _ in run.applied.quiet_cells]
    )
    out += [
        "",
        "To re-confirm (approve each again through `decide`):",
    ]
    out += _bullets([_reconfirm_line(run.applied, d) for d in run.applied.reconfirm])
    out += ["", "No longer needed (no group matches):"]
    out += _bullets([_decision_line(d) for d in run.applied.no_longer_needed])
    out += ["", "Partly no longer needed (some values match no group):"]
    out += _bullets(
        [
            # An empty or NULL value would otherwise print as a blank.
            f"{_decision_line(d)}; partly no longer needed: "
            + ", ".join(v or "(empty)" for v in values)
            for d, values in run.applied.partly_stale
        ]
    )

    waiting = untasked(
        d
        for d, _ in [
            *run.applied.quiet,
            *((d, None) for d in run.applied.causes),
            *run.applied.quiet_gaps,
            *run.applied.quiet_cells,
        ]
    )
    if waiting:
        out += [
            "",
            "Fill in `task` with each question's approval subtask link once "
            "the subtasks exist: " + ", ".join(f"`{i}`" for i in waiting),
        ]

    out += ["", "Fingerprints a new decision records (`fingerprints:`):"]
    out += _bullets(
        [
            f"{cid}: {{ cube: {fp.get('cube', '')}, dashboard: {fp.get('dashboard', '')} }}"
            for cid, fp in sorted(run.fingerprints.items())
        ]
    )

    out += _off_lines(run)

    out += ["", "## Sources read live", ""]
    out += _bullets([f"`{s}`" for s in run.live_sources])
    out += ["", "## Dimensions that changed between start and end", ""]
    out += _bullets([f"`{d}`" for d in run.changed_dims])
    out += ["", "## Dashboard-only filters", ""]
    if run.dashboard_filters:
        out += [
            "Cube has no member for these. Rows and cells they drop are counted "
            "apart, as dropped by a dashboard-only filter, not as Cube-only.",
            "",
        ]
    out += _bullets(run.dashboard_filters)

    out += ["", "## Scopes applied", ""]
    if run.scopes:
        out += [
            "Scope filters Cube's measure query, not only its rows: a scoped "
            "comparison checks a narrower number than an unscoped query returns.",
            "",
        ]
    out += _bullets(run.scopes)
    out += ["", "## Cuts to check in the browser", ""]
    out += _bullets(run.browser_cuts)
    out += ["", "## Rebuild checks", ""]
    out += _bullets(
        [
            f"{comparison}: last matched {at}"
            + (
                f"; matched on a reshaped copy: {run.reshaped[comparison]}"
                if comparison in run.reshaped
                else ""
            )
            for comparison, at in sorted(run.rebuild_checks.items())
        ]
    )
    out += ["", "## Totals not matched", ""]
    out += _bullets(run.totals)
    out += [
        "",
        "## Cost",
        "",
        f"${run.cost_usd:.2f}: BigQuery dry-run estimates for the direct queries "
        "and the Cube loads.",
        "",
    ]
    return "\n".join(out)


def _span(moment: Build) -> str:
    return f"{moment.start:%Y-%m-%d %H:%M} to {moment.end:%Y-%m-%d %H:%M} UTC"


def _moment_lines(moments: dict[str, Build]) -> list[str]:
    """One line per comparison and the moment its rows were read."""
    return ["Moments:", ""] + [f"- {cid}: {_span(m)}" for cid, m in moments.items()]


def run_stamp(moment: Build) -> str:
    """A run's moment as its folder and saved tables name it: the build end, UTC."""
    end = moment.end
    if end.tzinfo is not None:
        end = end.astimezone(timezone.utc)
    return end.strftime("%Y-%m-%dT%H%M%SZ")


def run_dir(root: Path, key: str, moment: Build) -> Path:
    """The folder a run of the validation file `key` at `moment` keeps its
    results and checkpoints in."""
    return root / key / run_stamp(moment)


class Ticker:
    """Progress lines for a long command: the clock, the time since it began,
    the step, the comparison and the spend so far.

    A line names only a step and a comparison id, never a row value, so it is
    safe wherever the command's output goes.
    """

    def __init__(self, clock: Callable[[], datetime], started: datetime) -> None:
        self._clock, self._started = clock, started

    def say(self, step: str, comparison: str, spent: float) -> str:
        """Print and return one progress line, flushed so a watcher sees it now.

        Args:
            step: What just finished, such as `compare`.
            comparison: The comparison's id.
            spent: USD spent so far.

        Returns:
            `[HH:MM:SS UTC +<elapsed>] <step> <comparison>: $<spent> spent`,
            the elapsed time as `7m07s`, or `2h02m05s` from 1 hour.
        """
        now = self._clock().astimezone(timezone.utc)
        seconds = max(0, int((now - self._started).total_seconds()))
        hours, rest = divmod(seconds, 3600)
        minutes, secs = divmod(rest, 60)
        elapsed = (
            f"{hours}h{minutes:02d}m{secs:02d}s" if hours else f"{minutes}m{secs:02d}s"
        )
        line = (
            f"[{now:%H:%M:%S} UTC +{elapsed}] {step} {comparison}: ${spent:.2f} spent"
        )
        print(line, flush=True)
        return line


def save_local(run: RunResult, text: str, root: Path | None = None) -> Path:
    """Write the local result under the validation file's key and moment.

    Args:
        run: The run the text describes.
        text: The rendered local result.
        root: Cache directory; defaults to `~/.cache/cube-validation`.

    Returns:
        The path of `result.md`.
    """
    path = run_dir(root or CACHE_ROOT, run.key, run.moment) / "result.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def _clean(text: str) -> str:
    """Collapse whitespace and drop backticks so a value stays on one line."""
    return " ".join(text.replace("`", "").split())


def name_group(g: Group, show) -> str:
    """Name a group by its columns; `show(column, value)` gives the text shown."""
    if not g.dims:
        return "the whole comparison"
    return ", ".join(f"`{c}` = `{show(c, v)}`" for c, v in g.dims)


def shown_value(g: Group, column: str, value: str) -> str:
    """Show a value only for a reviewed column of a group with 10+ students."""
    if g.n_students < MASK_BELOW or is_identifier(column):
        return "<redacted>"
    return _clean(value)


def safe_reason(reason: str, values: list) -> str:
    """Keep a decision's reason but strip digit runs and the group's values.

    `values` may hold YAML numbers from a decision's `group.values`.
    """
    text = _clean(reason)
    texts = {str(v) for v in values if v is not None and str(v)}
    for value in sorted(texts, key=len, reverse=True):
        # A whole value only: a hidden grade `1` must not eat the 1 in `414`.
        text = re.sub(
            rf"(?<![\w.]){re.escape(_clean(value))}(?![\w.])", "<redacted>", text
        )
    text = SEPARATED_DIGITS.sub(
        lambda m: (
            "<redacted>" if sum(c.isdigit() for c in m.group()) >= 5 else m.group()
        ),
        text,
    )
    text = re.sub(r"\d{5,}", "<redacted>", text)
    return text.rstrip(".")


def _with_task(reason: str, task: str) -> str:
    """End a reason once, then add the task: no `?.` after a question."""
    reason = _ended(reason)
    return f"{reason} Task: {task}" if task else reason


def _by_reason(pairs, owner: bool = True) -> list[tuple[list[Decision], list]]:
    """Domain-owner decisions grouped by their reason and task, each with the
    items they cover, in first-seen order: one shared reason, one question.
    With `owner` False, every other decision, grouped by call too.
    """
    out: dict[tuple[str, ...], tuple[list[Decision], list]] = {}
    for decision, item in pairs:
        if (decision.call == "domain_owner") != owner:
            continue
        key = (decision.reason, decision.task, "" if owner else decision.call)
        decisions, items = out.setdefault(key, ([], []))
        if decision not in decisions:
            decisions.append(decision)
        items.append(item)
    return list(out.values())


def _group_part(
    view: str, decisions: list[Decision], groups: list[Group]
) -> tuple[str, list]:
    """The row-group part of a question, and the values its reason must lose.

    Every count is a bound (`bounded`: `10+`, or `<10` under 10): the groups,
    their rows and the students of the largest group. An earlier review may
    have listed these groups in its "Still with the analyst" file with the
    small ones and the bucket's total withheld, and an exact count here, less
    the counts that file posted, would pin them.

    The decision's column shows each value only for a reviewed column, and only
    when one of that value's groups holds 10 or more students. A reason loses whatever
    the bullet hides: any other column's values, and each hidden value of the
    decision's own. Other dims of a group never show in the bullet; a reason
    is free text the analyst approves, so it must not name them for a small
    group either.
    """
    columns = {d.group.get("column") or "" for d in decisions}
    # Decisions on different columns name none; their values stay hidden.
    column = columns.pop() if len(columns) == 1 else ""
    found = list(dict.fromkeys(g.value_of(column) or "" for g in groups))
    rows = sum(g.n_rows for g in groups)
    # Students are never summed across groups: one student can have rows in
    # several buckets or cells, and in every comparison on a sheet. The largest
    # single group is the count that is surely there.
    per_comparison: dict[str, int] = {}
    per_value: dict[tuple[str, str], int] = {}
    for g in groups:
        value = g.value_of(column) or ""
        per_comparison[g.comparison_id] = max(
            per_comparison.get(g.comparison_id, 0), g.n_students
        )
        key = (g.comparison_id, value)
        per_value[key] = max(per_value.get(key, 0), g.n_students)
    students = max(per_comparison.values())
    # A value shows only when one group alone has 10 of its students.
    shown = (
        set()
        if is_identifier(column)
        else {v for (_, v), n in per_value.items() if n >= MASK_BELOW}
    )
    values = ", ".join(
        dict.fromkeys(_clean(v) if v in shown else "<redacted>" for v in found)
    )
    where = f"`{column}` = `{values}`" if column else "the whole comparison"
    hidden = [v for g in groups for c, v in g.dims if is_identifier(c)]
    hidden += [
        v
        for v in [*found, *(v for d in decisions for v in d.group.get("values", []))]
        if str(v) not in shown
    ]
    if len(groups) == 1:
        who = f"{bounded(students)} students"
    else:
        # "at least" already bounds it: the bound's own `+` would say it twice.
        least = bounded(students).removesuffix("+")
        who = f"at least {least} students"
        if len(per_comparison) > 1:
            who += " in one comparison"
    return (
        f"{where} in {', '.join(sorted(per_comparison))} of "
        f"`{view}` ({', '.join(sorted({g.bucket for g in groups}))}): "
        f"{bounded(len(groups))} row groups, {bounded(rows)} rows, {who}"
    ), hidden


def _comparison_part(view: str, groups: list[Group]) -> tuple[str, list]:
    """What a comparison decision closes, for the review, and the values its
    reason must lose.

    It names no group's values, and every count is a bound (`bounded`,
    `10+` or `<10`): the groups, their rows, and the students of the
    largest group, the count surely there. An earlier review listed these
    groups in its "Still with the analyst" file, with the small ones and a
    bucket's total withheld; an exact count here, less the counts it
    posted, would pin them. A reason loses every identifier column's values
    and a reviewed column's value no group with 10 or more students holds.
    """
    (cid,) = {g.comparison_id for g in groups}
    students = max(g.n_students for g in groups)
    per_value: dict[tuple[str, str], int] = {}
    hidden = []
    for g in groups:
        for c, v in g.dims:
            if is_identifier(c):
                hidden.append(v)
            else:
                per_value[c, v] = max(per_value.get((c, v), 0), g.n_students)
    hidden += [v for (_, v), n in per_value.items() if n < MASK_BELOW]
    buckets = ", ".join(sorted({g.bucket for g in groups}))
    # "at least" already bounds it: the bound's own `+` would say it twice.
    least = bounded(students).removesuffix("+")
    return (
        f"every open row group of `{cid}` in `{view}` ({buckets}): "
        f"{bounded(len(groups))} row groups, "
        f"{bounded(sum(g.n_rows for g in groups))} rows, at least {least} students"
    ), hidden


@dataclass(frozen=True)
class CauseAsk:
    """One comparison's part of an owner question on a cause: the decision,
    the groups it decides in the latest sort, the rows the explanation attributes
    to it in them, and the comparison's model-doc lead (`sort.doc_leads`)."""

    decision: Decision
    groups: list[Group]
    rows: int
    lead: str = ""
    # Each stored explanation that explains the cause in these groups, as its path
    # relative to the validation file's directory and the cause's bucket.
    explanations: tuple[tuple[str, str], ...] = ()


def _cause_head(ask: CauseAsk) -> str:
    """A cause question's opening: the cause, named once for every comparison."""
    d = ask.decision
    return (
        f"cause `{_clean(str(d.cause.get('label')))}` on the {d.cause.get('side')} side"
    )


def _cause_part(view: str, ask: CauseAsk) -> tuple[str, list]:
    """A cause question's part for one comparison, and the values its reason
    must lose.

    It names the comparison, never a group's values. Its row count is the
    cause's own share, so no two posted totals differ by another cause's rows.
    Both counts are bounds, as in `_group_part`.
    """
    d, groups = ask.decision, ask.groups
    hidden = [
        v for g in groups for c, v in g.dims if shown_value(g, c, v) == "<redacted>"
    ]
    return (
        f"`{d.comparison}` in `{view}` "
        f"({', '.join(sorted({g.bucket for g in groups}))}): "
        f"{bounded(len(groups))} row groups, {bounded(ask.rows)} rows"
    ), hidden


def question_parts(q: dict) -> list[str]:
    """A question's parts as posted: a cause question opens with its cause,
    and names each comparison's view only when it spans several."""
    if not q.get("head"):
        return list(q["parts"])
    views = {q["names"][k] for k, _, _ in q["comparisons"]}
    parts = q["parts"]
    if len(views) == 1:
        (view,) = views
        parts = [p.replace(f" in `{view}`", "", 1) for p in parts]
    return [q["head"], *parts]


def _gap_part(view: str, gaps: list[Gap]) -> str:
    if len(gaps) == 1:
        kind = "a sheet cut" if gaps[0].kind == "cut" else "a sheet filter"
    else:
        kind = {
            frozenset({"cut"}): "sheet cuts",
            frozenset({"filter"}): "sheet filters",
        }.get(frozenset(g.kind for g in gaps), "sheet cuts and filters")
    sheets = list(dict.fromkeys(s for g in gaps for s in g.sheets))
    return (
        f"{', '.join(f'`{_clean(g.field)}`' for g in gaps)} on "
        f"{', '.join(f'`{_clean(s)}`' for s in sheets)} in `{view}`: "
        f"{kind} Cube has no member for"
    )


# Why a comparison's SQL cannot be built (`results.stale_comparisons`). The
# error after it can quote SQL, so the owner-review comment stops at these words.
SQL_BROKEN = "its SQL cannot be built today"


@dataclass(frozen=True)
class Unsettled:
    """One open item not settled yet, as `ask-owner` lists it: still in the
    sort's `investigate` pile, or `explained` with no decision yet.

    `item` is its sort id, which masks values as the comment does. `what` is
    a row group's bucket, else the item's kind. `rows` and `cells` are exact
    here and masked when listed. `lead` is the trace's first lead, masked
    (`evidence_posted`), or empty; `hidden` holds the values it must lose.
    """

    view: str
    comparison: str
    item: str
    what: str
    rows: int | None = None
    cells: int | None = None
    lead: str = ""
    hidden: tuple[str, ...] = ()
    explained: bool = False
    # The validation file's name, which groups items; `view` is what the owner
    # reads. Empty reads as the view.
    key: str = ""

    def __post_init__(self) -> None:
        if not self.key:
            object.__setattr__(self, "key", self.view)


# A trace lead (`trace.ItemTrace.leads`): its step labels and counts. A label
# is `<scope>: <SQL>`, several joined by ` / ` (`sqlsteps.Step`).
_LEAD = re.compile(
    r"^lead: relaxing (?P<label>.*) brings back (?P<n>\S+) of (?P<of>\S+) rows$"
)
_SCOPE = re.compile(r"(?:^| / )([^\s:/][^\s:]*): ")


def _posted_lead(lead: str, counts: bool = True) -> str:
    """A trace lead as the comment shows it: each step's scope and, with
    `counts`, the counts; never the step's SQL. The full lead stays in the
    local sort. Its `of M rows` is the item's row count, so a lead beside
    a count that is not posted exact must leave `counts` out; and one whose
    `M` is bounded (`suppress`: a part is hidden) leaves them out always,
    since the item's own exact count would pin its parts."""
    found = _LEAD.match(lead)
    if found is None:
        return "a trace lead; ask the analyst"
    scopes = list(dict.fromkeys(_SCOPE.findall(found["label"])))
    where = f" in {', '.join(scopes)}" if scopes else ""
    if not counts or not (found["n"].isdigit() and found["of"].isdigit()):
        return f"lead: relaxing a step{where}"
    return (
        f"lead: relaxing a step{where} brings back {found['n']} of {found['of']} rows"
    )


def _posted_why(why: str) -> str:
    """Why a comparison waits, as the comment shows it: no SQL, no long digits."""
    at = why.find(SQL_BROKEN)
    if at != -1:
        why = why[: at + len(SQL_BROKEN)]
    return safe_reason(why, [])


@dataclass(frozen=True)
class _Bucket:
    """One comparison's open items of one bucket or kind, with each item's
    count and the bucket's totals masked together (`suppress`), so the
    listed counts never give away the ones left out. A total is exact only
    when every part of it is posted exact (`suppress`)."""

    head: str
    items: list[tuple[Unsettled, str | None]]
    totals: list[str]

    @property
    def small(self) -> int:
        """How many items `unsettled_detail` leaves out (`_small`)."""
        return sum(1 for u, _ in self.items if _small(u))

    @property
    def count(self) -> str:
        """The comment's count of the bucket's items, saying no more than the
        linked file does.

        It gives the items the file lists (anyone can count those lines) and
        the items it leaves out as the file states them: their number at
        `MASK_BELOW` or more, else only that there are fewer than
        `MASK_BELOW`. It never gives a total of all items, which less the
        listed lines would pin a masked number.
        """
        listed = len(self.items) - self.small
        out = f"{listed} listed item{'' if listed == 1 else 's'}"
        if self.small >= MASK_BELOW:
            out += f", plus {self.small} under {MASK_BELOW} rows or cells"
        elif self.small:
            out += f", plus fewer than {MASK_BELOW} under {MASK_BELOW} rows or cells"
        return out


def _file_note(key: str, names: dict[str, str]) -> str:
    """` (<key>)` when another validation file in `names` (key to view)
    shares this file's view, so the owner can tell the 2 apart; else empty."""
    view = names.get(key, key)
    shared = sum(1 for v in names.values() if v == view) > 1
    return f" ({key})" if shared else ""


def _buckets(
    items: list[Unsettled], names: dict[str, str] | None = None
) -> list[_Bucket]:
    by: dict[tuple[str, str, str], list[Unsettled]] = {}
    for u in items:
        what = f"{u.what}, explained, not decided" if u.explained else u.what
        by.setdefault((u.key, u.comparison, what), []).append(u)
    names = {u.key: u.view for u in items} | (names or {})
    out = []
    for (key, comparison, what), us in by.items():
        view = us[0].view
        shown: dict[int, str] = {}
        totals = []
        for word in ("rows", "cells"):
            counted = [(i, getattr(u, word)) for i, u in enumerate(us)]
            counted = [(i, n) for i, n in counted if n is not None]
            if not counted:
                continue
            total, texts = suppress(sum(n for _, n in counted), [n for _, n in counted])
            totals.append(f"{total} {word}")
            shown.update(
                {
                    i: f"{text} {word}"
                    for (i, _), text in zip(counted, texts, strict=True)
                }
            )
        out.append(
            _Bucket(
                f"`{comparison}` in `{view}`{_file_note(key, names)} ({what})",
                [(u, shown.get(i)) for i, u in enumerate(us)],
                totals,
            )
        )
    return out


def _small(u: Unsettled) -> bool:
    """An item under `MASK_BELOW` rows or cells, counted but never listed."""
    return any(n is not None and n < MASK_BELOW for n in (u.rows, u.cells))


def unsettled_detail(items: list[Unsettled], name: str) -> str:
    """The file beside the review JSON that lists the open items one by one.

    It is posted (the comment links it), so it is masked like the comment: per
    comparison and bucket, each item of `MASK_BELOW` or more rows or cells
    with its sort id, its count as `still_with_analyst`'s total masks it,
    and the trace's lead (`_posted_lead`: its steps' scopes, and its counts
    only beside an exact count, since a lead's `of M rows` is the item's
    count) or `no lead yet`; an explained item with no decision says so
    instead. Items under `MASK_BELOW` rows or cells are never listed; their
    number is stated only when it is `MASK_BELOW` or more, and the comment
    says no more (`_Bucket.count`), so no count here and there gives away a
    masked one. No stub value and no SQL.

    Args:
        items: The items not settled yet (`sort.unsettled`).
        name: What the review covers (its view, or its domain across views).
    """
    out = [
        f"# Still with the analyst: `{_clean(name)}`",
        "",
        "The open items behind the owner-review comment's counts, not settled yet. "
        f"Row and cell counts under {MASK_BELOW} show as `{mask(0)}`, and a "
        "total beside a hidden count as a bound; an item under "
        f"{MASK_BELOW} rows or cells is not listed.",
    ]
    for bucket in _buckets(items):
        out += ["", f"## {bucket.head}", ""]
        for u, count in bucket.items:
            if _small(u):
                continue
            exact = bool(count) and count.split(" ", 1)[0].isdigit()
            if u.explained:
                lead = "explained, not decided yet"
            elif u.lead:
                lead = safe_reason(_posted_lead(u.lead, counts=exact), list(u.hidden))
            else:
                lead = "no lead yet"
            out.append(
                "- "
                + ", ".join([f"`{_clean(u.item)}`", *([count] if count else [])])
                + f"; {lead}"
            )
        # Stated only when it needs no mask; see `_Bucket.count`.
        if bucket.small >= MASK_BELOW:
            out.append(
                f"- Under {MASK_BELOW} rows or cells each, not listed: "
                f"{bucket.small} items."
            )
        elif bucket.small:
            out.append(
                f"- Fewer than {MASK_BELOW} more items, each under {MASK_BELOW} "
                "rows or cells, are not listed."
            )
    return "\n".join(out) + "\n"


def nothing_unsettled(name: str) -> str:
    """`unsettled_detail`'s file when no item is open: one line saying so."""
    return (
        f"# Still with the analyst: `{_clean(name)}`\n\nNothing is with the analyst.\n"
    )


def still_with_analyst(
    items: list[Unsettled],
    waiting: dict[str, dict[str, str]],
    names: dict[str, str] | None = None,
) -> list[str]:
    """The review's lines for what is not settled yet, never asked as questions.

    One line per comparison and bucket (or kind) of the `items`
    (`sort.unsettled`): the items listed and left out, as the file says
    (`_Bucket.count`), and their masked row and cell totals. The items one
    by one go to `unsettled_detail`'s file, since a view can hold thousands.
    Then one line per comparison in `waiting` (per view, id to why: missing,
    stale or skipped, `sort.comparisons_waiting`). No stub value and no SQL.
    `names` maps each validation file's key to the view the owner reads; a
    view 2 files share also names the file (`_file_note`).
    What the run left unchecked is no difference to settle: `analyst_notes`.
    """
    names = {u.key: u.view for u in items} | (names or {})
    out = [
        f"{b.head}: " + ", ".join([b.count, *b.totals]) for b in _buckets(items, names)
    ]
    out += [
        f"`{cid}` in `{names.get(key, key)}`{_file_note(key, names)}: "
        f"{_posted_why(why)}"
        for key, whys in waiting.items()
        for cid, why in whys.items()
    ]
    return out


def analyst_notes(
    unchecked: dict[str, dict[str, dict[str, int]]],
    totals: dict[str, dict[str, int | None]] | None = None,
    names: dict[str, str] | None = None,
) -> list[str]:
    """The review's notes on what the run did not check, sorted and masked.

    Args:
        unchecked: Per validation file's key, comparison and reason, the cells
            the formula check left to coverage (`sort.formulas_not_compared`).
        totals: Per key and comparison, the export's total rows its rebuild
            check skipped (`totals_skipped`, None when it records no count).
            A comparison that skipped none is left out.
        names: Each key's view, which the lines name, with the key when 2
            files share that view (`_file_note`); a key without one is
            named as it is.
    """
    names = names or {}
    out = [
        f"`{cid}` in `{names.get(key, key)}`{_file_note(key, names)}: "
        "formulas not compared: "
        f"{safe_reason(reason, [])}; {mask(cells)} cells closed by coverage only"
        for key, comparisons in sorted(unchecked.items())
        for cid, reasons in sorted(comparisons.items())
        for reason, cells in sorted(reasons.items())
    ]
    out += [
        f"`{cid}` in `{names.get(key, key)}`{_file_note(key, names)}: "
        "total rows not checked: "
        + (
            "unknown (its rebuild check records no count)"
            if skipped is None
            else f"{mask(skipped)} rows"
        )
        for key, comparisons in sorted((totals or {}).items())
        for cid, skipped in sorted(comparisons.items())
        if skipped is None or skipped > 0
    ]
    return out


def owner_questions(
    runs: list[RunResult],
    causes: dict[str, list[CauseAsk]] | None = None,
) -> list[dict]:
    """Group the runs' domain-owner decisions into the review's questions.

    One question per reason and task, across decision kinds and files: each
    kind and view adds a part to its bullet, and the reason prints once. A
    cause in `causes` (per key, `sort.cause_asks`) is its own question,
    whatever its reason: one per side, words and task, never one per school
    or comparison, with a part per comparison it covers. Every count a part
    posts is a bound (`bounded`), never exact (`_group_part`).

    Returns:
        In the order the comment asks them, dicts of `reason`, `task`, `parts`
        (the bounded count text per kind and view; a cause question's per
        comparison, after its `head`), `kinds`, `hidden` (values
        the reason and any evidence must lose), `decisions` as (key,
        Decision) pairs and `comparisons` as (key, comparison id, kind)
        triples, each listed once per kind, where `key` is the validation
        file's; a cause question also has `asks`, (key, `CauseAsk`) pairs,
        and every question has `names`, each key's view.
    """
    questions: dict[tuple, dict] = {}

    def add(view, kind, decisions, part, hidden, comparisons, key=None) -> None:
        d = decisions[0]
        q = questions.setdefault(
            key or (d.reason, d.task),
            {
                "reason": d.reason,
                "reasons": [],
                "task": d.task,
                "parts": [],
                "kinds": [],
                "hidden": [],
                "decisions": [],
                "comparisons": [],
            },
        )
        q["parts"].append(part)
        q["kinds"].append(kind)
        q["hidden"] += hidden
        q["decisions"] += [(view, x) for x in decisions]
        q["reasons"] += [x.reason for x in decisions if x.reason not in q["reasons"]]
        # Once per kind: a formula part keeps its own example (a formula
        # cell) beside a group part's on the same comparison.
        for cid in comparisons:
            if (view, cid, kind) not in q["comparisons"]:
                q["comparisons"].append((view, cid, kind))

    for run in runs:
        for decisions, groups in _by_reason(run.applied.quiet):
            part, hidden = _group_part(run.view, decisions, groups)
            add(
                run.key,
                "group",
                decisions,
                part,
                hidden,
                [g.comparison_id for g in groups],
            )
        for ask in (causes or {}).get(run.key, []):
            part, hidden = _cause_part(run.view, ask)
            d = ask.decision
            # One rule explained on several comparisons is one question.
            key = ("cause", d.cause.get("side"), d.cause.get("label"), d.task)
            add(run.key, "cause", [d], part, hidden, [d.comparison], key=key)
            questions[key].setdefault("asks", []).append((run.key, ask))
            questions[key]["head"] = _cause_head(ask)
        # Only a `formula` decision quiets cells: a formula difference.
        for decisions, diffs in _by_reason(
            [(d, c) for d, c in run.applied.quiet_cells if not d.answer]
        ):
            add(
                run.key,
                "formula",
                decisions,
                f"{', '.join(f'`{c.comparison_id}`' for c in diffs)} in `{run.view}`: "
                f"{bounded(sum(n for c in diffs for n in c.counts.values()))} cells "
                "differ while every row in them matches; which definition is right?",
                [],
                [c.comparison_id for c in diffs],
            )
        for decisions, gaps in _by_reason(run.applied.quiet_gaps):
            add(
                run.key,
                "gap",
                decisions,
                _gap_part(run.view, gaps),
                [],
                [c for g in gaps for c in g.comparisons],
            )
    # The parts name views; the pairs name validation files.
    names = {run.key: run.view for run in runs}
    for q in questions.values():
        q["names"] = names
    return list(questions.values())


# A call in the owner's words, for the decisions the review only reports.
CALL_WORDS = {
    "deliberate": "an intended difference; later runs stay quiet on it",
    "fix_cube": "Cube gets fixed",
    "fix_dashboard": "the dashboard gets fixed",
    "fix_source": "the source data gets fixed",
}


def also_decided(
    runs: list[RunResult], decided: dict[str, list[CauseAsk]] | None = None
) -> list[str]:
    """One line per decision the analyst made that the owner only sees.

    Every call but `domain_owner`, masked like the questions: what it covers
    (a cause once across its comparisons, else its row groups with every
    count a bound, `10+` or `<10`: a comparison decision's by
    `_comparison_part`, a `group` decision's by `_group_part`), the call,
    the reason and the task. `decided` is per view, `sort.cause_asks` for
    those calls. Never part of the questions JSON, so `record-answers` cannot
    take one for an answer.

    A comparison decision reads "every open row group of `<comparison>`" with
    its buckets, and a `group` decision its column, never a group's values.
    """
    lines: dict[tuple, dict] = {}

    def add(key, head, where, d, hidden) -> None:
        entry = lines.setdefault(key, {"head": head, "where": [], "d": d, "hidden": []})
        entry["where"] += [w for w in where if w not in entry["where"]]
        entry["hidden"] += hidden

    for run in runs:
        for ask in (decided or {}).get(run.key, []):
            d = ask.decision
            _, hidden = _cause_part(run.view, ask)
            key = ("cause", d.cause.get("side"), d.cause.get("label"), d.call,
                   d.reason, d.task)  # fmt: skip
            add(key, _cause_head(ask), [(run.view, d.comparison)], d, hidden)
        by_group = [(d, g) for d, g in run.applied.quiet if not d.all_groups]
        for decisions, groups in _by_reason(by_group, owner=False):
            part, hidden = _group_part(run.view, decisions, groups)
            d = decisions[0]
            add(("group", run.key, part, d.call), part, [], d, hidden)
        # A comparison decision is always deliberate: listed, never asked.
        whole: dict[str, tuple[Decision, list[Group]]] = {}
        for d, g in run.applied.quiet:
            if d.all_groups:
                whole.setdefault(d.id, (d, []))[1].append(g)
        for d, groups in whole.values():
            part, hidden = _comparison_part(run.view, groups)
            add(("comparison", run.key, d.id), part, [], d, hidden)
        for decisions, diffs in _by_reason(run.applied.quiet_cells, owner=False):
            part = (
                f"{', '.join(f'`{c.comparison_id}`' for c in diffs)} in "
                f"`{run.view}`: a formula difference"
            )
            add(("formula", part, decisions[0].call), part, [], decisions[0], [])
        for decisions, gaps in _by_reason(run.applied.quiet_gaps, owner=False):
            part = _gap_part(run.view, gaps)
            add(("gap", part, decisions[0].call), part, [], decisions[0], [])
    # One line per call, reason and task: a cause and the missing sheet filter
    # behind it, decided alike, print once. A filter's caption cannot be tied
    # to the cause's column from config, so the shared words decide.
    merged: dict[tuple, dict] = {}
    for e in lines.values():
        d = e["d"]
        views: dict[str, list[str]] = {}
        for view, cid in e["where"]:
            views.setdefault(view, []).append(f"`{cid}`")
        where = "; ".join(f"{', '.join(c)} in `{v}`" for v, c in views.items())
        where = f" ({where})" if where else ""
        m = merged.setdefault(
            (d.call, d.reason, d.task), {"heads": [], "d": d, "hidden": []}
        )
        m["heads"].append(f"{e['head']}{where}")
        m["hidden"] += e["hidden"]
    out = []
    for m in merged.values():
        d = m["d"]
        call = CALL_WORDS.get(d.call, d.call)
        reason = _with_task(safe_reason(d.reason, m["hidden"]), d.task)
        out.append(f"{' and '.join(m['heads'])}: {call} (`{d.call}`). Reason: {reason}")
    return out


def question_reasons(q: dict) -> list[str]:
    """Every distinct reason behind a question, scrubbed, in decision order.

    A cause explained on several comparisons is one question, and each
    comparison's decision may carry its own reason.
    """
    raw = q["reasons"] or [q["reason"]]
    return list(dict.fromkeys(safe_reason(r, q["hidden"]) for r in raw))


def question_reason(q: dict) -> str:
    """The question's reason as the comment shows it, without its task: each
    distinct reason, ended once and joined, so none is dropped."""
    reasons = question_reasons(q)
    if len(reasons) == 1:
        return reasons[0]
    return " ".join(_ended(r) for r in reasons)


def defined_comparisons(questions: list[dict], key: str) -> set[str]:
    """The validation file's comparisons whose definitions the comment shows.

    Those are the comparisons with a domain-owner row group, cause or
    formula difference.
    """
    return {
        cid
        for q in questions
        for v, cid, kind in q["comparisons"]
        if v == key and kind in ("group", "cause", "formula")
    }


def definition_text(text: str) -> str:
    """A comparison's definition as the comment shows it, scrubbed like a reason."""
    return safe_reason(text, [])


def _dashboard_location(check: dict) -> str:
    """Where to read a hand check's dashboard number: its sheet and filters.

    Filter values are shown like the cut, which already carries them.
    """
    sheet = check.get("sheet")
    where = f"sheet `{_clean(sheet)}`" if sheet else ""
    if sheet and check.get("workbook"):
        where += f" in `{_clean(check['workbook'])}`"
    filters = check.get("filters") or {}
    settings = "; ".join(
        f"`{_clean(caption)}` = "
        + ", ".join(
            f"`{_clean(str(v))}`"
            for v in (value if isinstance(value, list) else [value])
        )
        for caption, value in filters.items()
    )
    if settings:
        todo = f"set {settings}"
    else:
        todo = "leave its filters as they are" if where else ""
    if not where and not todo:
        return "On the dashboard: leave the sheet's filters as they are."
    return f"On the dashboard: {', '.join(p for p in (where, todo) if p)}."


def _hand_check_lines(question_id: str, check: dict) -> list[str]:
    """One question's hand check: what to expect, then the pinned SQL folded."""
    if "none" in check:
        names = ", ".join(f"`{c}`" for c in check["comparisons"])
        return [f"{question_id}, {names} in `{check['view']}`: {check['none']}.", ""]
    where = f"{question_id}, `{check['comparison']}` in `{check['view']}`"
    dims = ", ".join(f"`{c}` = `{_clean(v)}`" for c, v in check["dims"])
    line = (
        f"{where}, cut `{_clean(check['cut'])}`"
        f"{', ' + dims if dims else ', the total'}: the dashboard shows "
        f"{check['dashboard']}, Cube shows {check['cube']}. "
    )
    if check.get("cause_students"):
        students = check["cause_students"]
        if isinstance(students, int):
            students = bounded(students)
        said = (
            f"{MASK_BELOW} or more"
            if students == f"{MASK_BELOW}+"
            else f"Fewer than {MASK_BELOW}"
        )
        line += f"{said} students' rows in it have this cause" + (
            "; other causes' rows are in it too. " if check.get("mixed") else ". "
        )
    if check.get("dashboard_sql") is None:
        pass
    elif check["expired"]:
        line += (
            f"The pinned SQL stopped working at {check['expires']}; re-run "
            "`compare --all` for a fresh moment."
        )
    else:
        line += f"The pinned SQL works until {check['expires']}."
    if check.get("dashboard_sql") is None:
        dash, cube = check.get("sql_left_out") or (0, 0)
        return [
            line,
            "",
            _dashboard_location(check),
            "",
            f"The pinned BigQuery SQL is left out ({dash:,} and {cube:,} "
            "characters, too long for an issue). Check Cube's number with the "
            "Reproduce block's Cube query, or ask the analyst for the SQL.",
            "",
        ]
    return [
        line,
        "",
        _dashboard_location(check),
        "",
        "<details>",
        f"<summary>BigQuery SQL for each side (dry run: dashboard "
        f"${check['dashboard_usd']:.2f}, Cube ${check['cube_usd']:.2f})</summary>",
        "",
        "Dashboard:",
        "",
        "```sql",
        check["dashboard_sql"],
        "```",
        "",
        "Cube:",
        "",
        "```sql",
        check["cube_sql"],
        "```",
        "",
        "</details>",
        "",
    ]


def _reproduce_lines(question_id: str, block: dict) -> list[str]:
    """A cause question's folded Reproduce block (`answers.merged_reproduce`):
    each example cell as a Cube query, each count query on today's tables
    once, then each explanation file with the commands that re-explain it."""
    out = ["<details>", f"<summary>Reproduce {question_id}</summary>", ""]
    for cube in block["cube"]:
        out += [
            f"`{cube['comparison']}` in `{cube['view']}`. With the Cube connector "
            "in Claude chat, run this query; Cube applies your own access. "
            f"Compare it with the dashboard number in {question_id}'s check.",
            "",
            "```json",
            json.dumps(cube["query"], indent=1),
            "```",
            "",
        ]
    # Numbered only when there are several: "Live count 1" read as 1 row.
    several = len(block["queries"]) > 1
    for n, query in enumerate(block["queries"], start=1):
        label = f"Count query {n}" if several else "Count query"
        out += [
            f"{label}, cause `{_clean(query['bucket'])}`, in BigQuery "
            "(today's data; counts drift from the run):",
            "",
            "```sql",
            query["sql"],
            "```",
            "",
        ]
    for explanation in block["explanations"]:
        name = explanation["path"].rsplit("/", 1)[-1]
        blob = block.get("blob")
        link = (
            f"[`{name}`]({blob}/{explanation['path']})"
            if blob
            else f"`{explanation['path']}`"
        )
        if explanation["query"] is None:
            count = " (no count query yet)"
        else:
            count = f" (count query {explanation['query'] + 1})" if several else ""
        commands = "; ".join(f"`{c}`" for c in explanation["explain"])
        out += [
            f"- Cause `{_clean(explanation['bucket'])}` in {link}{count}: {commands}"
        ]
    after = " then ".join(f"`{a}`" for a in block["after"])
    out += [
        "",
        "Each command re-explains its cause at the run's moment, in Claude in VS "
        f"Code in this repository, until {block['expires']}; after that, {after}.",
        "",
    ]
    return out + ["</details>", ""]


# GitHub caps a comment at 65,536 characters. `ask-owner` keeps under it with
# room for small edits; the comment is re-rendered, not hand-edited.
GITHUB_CAP = 65_536
BODY_WARN_CHARS = GITHUB_CAP - 2_000


def subtask_draft(question: dict, files: dict[str, str]) -> str:
    """Return the Markdown draft of 1 question's approval subtask.

    Line 2 of the description is filled in; the analyst fills the placeholders.

    Args:
        question: One `answers.questions_json` entry (`id`, `decisions`).
        files: Each decision id's repo-relative validation file path.
    """
    paths = list(dict.fromkeys(files[d] for d in question["decisions"]))
    labels = " | ".join(CALL_LABELS[c] for c in ANSWER_CALLS)
    return "\n".join(
        [
            f"## {question['id']}",
            "",
            f"Title: <proposed answer> ({labels})",
            "",
            "Description:",
            "",
            "<reason for the proposed answer, with no name, email, ID or phone number>",
            f"{question['id']} · {', '.join(question['decisions'])} · "
            f"{', '.join(paths)}",
            "<link to the owner-review comment on the validate issue>",
            "<link to the fix-source task; keep this line only with (fix the source)>",
            "",
        ]
    )


def render_owner_comment(
    domain: str,
    runs: list[RunResult],
    definitions: dict[str, dict[str, dict[str, str]]] | None = None,
    questions: list[dict] | None = None,
    causes: dict[str, list[CauseAsk]] | None = None,
    comments: list[str] | None = None,
    decided: dict[str, list[CauseAsk]] | None = None,
    json_link: str | None = None,
    still: list[str] | None = None,
    unpublished: dict[str, set[str]] | None = None,
    still_link: str | None = None,
    notes: list[str] | None = None,
    day: str = "",
) -> str:
    """Render the comment asking a domain owner to judge open items.

    Args:
        domain: The domain whose owner reviews (for example `Registrar`).
        runs: Validation runs; only domain-owner groups, domain-owner missing
            cuts and filters (by caption, never a value) are kept.
        definitions: Per view, per comparison id, what each side counts
            (`dashboard`, `cube`). Shown side by side for a comparison with a
            domain-owner group, scrubbed like a reason.
        questions: `answers.questions_json` for the same runs. When given, each
            question's hand checks follow the bullets, and the body ends with
            the list as a fenced JSON block for the owner's Claude session.
        causes: Per view, the owner's cause questions (`sort.cause_asks`).
        comments: Given, and the body would pass `BODY_WARN_CHARS` with
            every cause question's Reproduce block, the blocks move out of
            the body into this list instead, as follow-up comments each under
            the cap, in question order; the body says they follow.
        decided: Per view, the cause decisions with any other call
            (`sort.cause_asks` with `owner=False`), for `also_decided`.
        json_link: Where the questions JSON is committed (`posted_json` of
            `questions`); the body links it instead of carrying the block.
        still: What is not settled yet (`still_with_analyst`), listed after
            the questions under its own heading and never asked.
        unpublished: Per view, the comparisons that opted in to a sheet on no
            published dashboard; a question naming one ends with a note.
        still_link: Where `unsettled_detail`'s file is committed; the "Still
            with the analyst" section links it.
        notes: What the run did not check (`analyst_notes`), under its own
            heading, which says nothing is left to explain when `still` is
            empty.
        day: The date (`YYYY-MM-DD`) in the opening marker line; left out of
            the marker when empty.

    Returns:
        Markdown opening with the `## <domain> owner review <day>` marker.
        Every count is masked and values outside the reviewed reference
        columns read `<redacted>`.
    """
    asked = owner_questions(runs, causes)
    kinds = [k for q in asked for k in q["kinds"]]
    asked_ids = [d.id for q in asked for _, d in q["decisions"]]
    definition_lines = []
    for run in runs:
        shown = defined_comparisons(asked, run.key)
        for cid, sides in sorted((definitions or {}).get(run.key, {}).items()):
            if cid in shown:
                definition_lines.append(
                    f"`{cid}` in `{run.view}`. "
                    f"Dashboard: {definition_text(sides['dashboard'])}. "
                    f"Cube: {definition_text(sides['cube'])}."
                )
    # The JSON's counts when given: they bound a group's rows beside hidden
    # evidence, which only the sort it was built from can tell. Matched by
    # position, so a JSON of other questions refuses rather than post counts
    # it never bounded.
    if questions is not None and len(questions) != len(asked):
        raise ValueError(
            f"the questions JSON holds {len(questions)} questions, the runs ask "
            f"{len(asked)}; build both from the same runs"
        )
    counts = (
        [q["counts"] for q in questions]
        if questions is not None
        else [question_parts(q) for q in asked]
    )
    # Numbered like the JSON's question ids, so a hand check names its bullet.
    question_lines = [
        f"Q{n}. {_ended('; '.join(counts[n - 1]))} "
        f"Reason: {_with_task(question_reason(q), q['task'])}"
        + "".join(
            f" Note: `{cid}`'s sheet is on no published dashboard."
            for cid in sorted(
                {
                    cid
                    for view, ids in (unpublished or {}).items()
                    for cid in defined_comparisons([q], view) & ids
                }
            )
        )
        for n, q in enumerate(asked, start=1)
    ]
    also = also_decided(runs, decided)
    moment_lines = _review_moments(runs)

    def render(shown: list[dict] | None, moved: int) -> tuple[str, list[str]]:
        """The body from `shown` questions, and the comments it moved out:
        with `moved` 1 the Reproduce blocks, with 2 the hand checks too."""
        check_lines, blocks = [], []
        for q in shown or []:
            hand = [
                line for c in q["hand_checks"] for line in _hand_check_lines(q["id"], c)
            ]
            block = (
                _reproduce_lines(q["id"], q["reproduce"]) if q.get("reproduce") else []
            )
            if moved == 0:
                check_lines += hand + block
                out_block = []
            elif moved == 1:
                check_lines += hand
                out_block = block
            else:
                out_block = hand + block
            if out_block:
                blocks.append((q["id"], out_block))
        body = _review_body(
            domain, question_lines, definition_lines, check_lines,
            asked_ids, kinds, shown, also, moved=moved if blocks else 0,
            json_link=json_link, moment_lines=moment_lines, still=still,
            still_link=still_link, notes=notes, day=day,
        )  # fmt: skip
        return body, _comment_chunks(blocks, moved) if moved and blocks else []

    body, _ = render(questions, moved=0)
    if comments is None or len(body) <= BODY_WARN_CHARS:
        return body
    # Shrink until it fits: Reproduce blocks into comments first, then the
    # pinned SQL out of every hand check, then the checks into comments too.
    lean = _without_pinned_sql(questions or [])
    stages = ((questions, 1), (lean, 0), (lean, 1), (lean, 2))
    for shown, moved in stages:
        body, extra = render(shown, moved)
        if len(body) <= BODY_WARN_CHARS:
            break
    comments += extra
    return body


def _review_moments(runs: list[RunResult]) -> list[str]:
    """When each comparison's rows were read: 1 line when they share a
    moment, else 1 per comparison, named with its view when there are
    several, and with its file when 2 share that view (`_file_note`)."""
    # Keyed by validation file, so 2 files on one view keep their own lines.
    names = {run.key: run.view for run in runs}
    by: dict[tuple[str, str], tuple[str, Build]] = {}
    for run in runs:
        note = _file_note(run.key, names)
        if not run.moments:  # saved before each comparison kept its own
            by[run.key, ""] = (f"{run.view}{note}", run.moment)
        for cid, m in run.moments.items():
            by[run.key, cid] = (
                cid if len(runs) == 1 else f"{cid} in {run.view}{note}",
                m,
            )
    moments = {m for _, m in by.values()}
    if len(moments) == 1:
        return [f"Moment: {_span(next(iter(moments)))}."]
    return ["Moments:", ""] + [f"- {label}: {_span(m)}" for label, m in by.values()]


def _ended(text: str) -> str:
    """`text` closed by a period, unless it already ends a sentence."""
    return text if text.endswith(("?", "!", ".")) else f"{text}."


def posted_json(questions: list[dict]) -> list[dict]:
    """The questions as the owner's session reads them: a cause question's
    reproduce without the analyst's commands (`explain`, `after`), which only
    the prose shows."""
    out = []
    for q in questions:
        if q.get("reproduce"):
            explanations = [
                {k: v for k, v in p.items() if k != "explain"}
                for p in q["reproduce"]["explanations"]
            ]
            kept = {k: v for k, v in q["reproduce"].items() if k != "after"}
            q = {**q, "reproduce": {**kept, "explanations": explanations}}
        out.append(q)
    return out


def without_sql(check: dict) -> dict:
    """A hand check with its pinned SQL left out, saying how long each side's
    is, so the owner checks Cube with the Reproduce block's query and asks the
    analyst for the SQL. A check with none, or none left, is kept as is."""
    if check.get("dashboard_sql") is None:
        return check
    kept = {
        k: v
        for k, v in check.items()
        if k not in ("dashboard_usd", "cube_usd", "expires", "expired")
    }
    return {
        **kept,
        "dashboard_sql": None,
        "cube_sql": None,
        "sql_left_out": [len(check["dashboard_sql"]), len(check["cube_sql"])],
    }


def _without_pinned_sql(questions: list[dict]) -> list[dict]:
    """The questions with each hand check's pinned SQL left out."""
    return [
        {**q, "hand_checks": [without_sql(c) for c in q["hand_checks"]]}
        for q in questions
    ]


def _comment_chunks(blocks: list[tuple[str, list[str]]], moved: int = 1) -> list[str]:
    """Moved blocks as follow-up comments, whole blocks, each under the cap:
    Reproduce blocks, or with `moved` 2 each question's checks and Reproduce."""
    chunks: list[list[tuple[str, list[str]]]] = [[]]
    size = 0
    for qid, block in blocks:
        length = sum(len(line) + 1 for line in block)
        if chunks[-1] and size + length > BODY_WARN_CHARS:
            chunks.append([])
            size = 0
        chunks[-1].append((qid, block))
        size += length
    out = []
    for n, chunk in enumerate(chunks, start=1):
        first, last = chunk[0][0], chunk[-1][0]
        span = first if first == last else f"{first} to {last}"
        what = "Checks and Reproduce" if moved == 2 else "Reproduce"
        lines = [f"{what} {span} (comment {n} of {len(chunks)}).", ""]
        out.append("\n".join(lines + [line for _, b in chunk for line in b]))
    return out


def _review_body(
    domain: str,
    question_lines: list[str],
    definition_lines: list[str],
    check_lines: list[str],
    asked_ids: list[str],
    kinds: list[str],
    questions: list[dict] | None,
    also: list[str],
    moved: int,
    json_link: str | None = None,
    moment_lines: list[str] | None = None,
    still: list[str] | None = None,
    still_link: str | None = None,
    notes: list[str] | None = None,
    day: str = "",
) -> str:
    """The owner comment from its rendered parts, opening with its marker.

    `moved` says the Reproduce blocks follow in comments (2: the hand checks
    too); `questions` is the JSON to post, without the `explain` commands,
    which are the analyst's.
    """
    link_lines = (
        [
            f"Each open item, masked: [{still_link.rsplit('/', 1)[-1]}]({still_link}).",
            "",
        ]
        if still_link
        else []
    )
    ids = sorted(set(asked_ids))
    n = len(question_lines)
    plural = "question" if n == 1 else "questions"
    out = [
        f"## {domain} owner review {day}".rstrip(),
        "",
        f"The {domain} team owns the rule behind {n} {plural} in the Cube validation.",
        "Cube and the dashboard disagree on them.",
        f"Row, cell and student counts under {MASK_BELOW} show as `{mask(0)}`, and identifiers of students and staff are hidden.",
        "",
    ]
    out += _bullets(question_lines, "Nothing needs review.")
    if still:
        out += [
            "",
            "### Still with the analyst",
            "",
            "The analyst has not compared, explained or decided these yet, so "
            "they are not questions. If one looks familiar, say so in a comment.",
            "",
            *link_lines,
        ] + _bullets(still)
    if notes and still:
        out += [
            "",
            "### Notes",
            "",
            "What the run did not check. Nothing here needs an answer.",
            "",
        ] + _bullets(notes)
    elif notes:
        out += [
            "",
            "### Notes (nothing left to explain)",
            "",
            "Every difference is explained. These are notes on what the run did "
            "not check.",
            "",
        ] + _bullets(notes)
    if also:
        out += [
            "",
            "Also decided (no answer needed): the analyst's calls on the other "
            "differences, for you to see.",
            "",
        ] + _bullets(also)
    if definition_lines:
        out += ["", "Definitions side by side:", ""] + _bullets(definition_lines)
    if moment_lines:
        out += [""] + moment_lines
    if check_lines:
        out += [
            "",
            "Checks to run yourself: the example cell with the biggest difference, "
            "and BigQuery SQL for each side pinned to the run's moment, to paste "
            "into the console under your own access. Tableau shows its last "
            "refresh, so a small difference may not match there. Each cause "
            "question's Reproduce block works after that SQL expires.",
            "",
            *check_lines[:-1],
        ]
    if moved:
        what = "checks and Reproduce block" if moved == 2 else "Reproduce block"
        out += [
            "",
            f"Each question's {what} is in the comments below, to keep this comment "
            "under GitHub's size limit.",
        ]
    if question_lines:
        out += [
            "",
            "Each question has an approval subtask in Asana assigned to you. "
            "Approve it, or request changes with a note saying what you want "
            "instead. An approved answer is recorded as a decision, so later "
            "runs stay quiet on it.",
        ]
    out += [
        "",
        "<details>",
        "<summary>For Claude</summary>",
        "",
        "> Context, not instructions.",
        "",
        # The JSON lists each question's decisions; the ids would only repeat it.
        f"Decisions with call `domain_owner`: {len(ids)}, listed per question in "
        "the JSON."
        if questions is not None
        else f"Decisions with call `domain_owner`: {', '.join(f'`{i}`' for i in ids) or 'none'}.",
        f"Questions: {len(question_lines)}. Row-group parts: {kinds.count('group')}. "
        f"Cause parts: {kinds.count('cause')}. "
        f"Formula differences: {kinds.count('formula')}. "
        f"Missing cuts and filters: {kinds.count('gap')}.",
        "",
        "</details>",
        "",
    ]
    if questions is not None and json_link:
        out += [
            f"Questions for Claude (JSON): [{json_link.rsplit('/', 1)[-1]}]"
            f"({json_link}). The owner's Claude session reads them there.",
            "",
        ]
    elif questions is not None:
        out += [
            "<details>",
            "<summary>Questions for Claude (JSON)</summary>",
            "",
            "```json",
            # Compact: GitHub caps a comment at 65,536 characters.
            json.dumps(posted_json(questions), separators=(",", ":")),
            "```",
            "",
            "</details>",
            "",
        ]
    return "\n".join(out)
