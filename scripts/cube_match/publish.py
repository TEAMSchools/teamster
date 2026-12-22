"""What a dashboard's result says to stakeholders: a docs page, Cube's
`ai_context` drafts, and the Asana update. Claude posts; this only drafts."""

from __future__ import annotations

from .dashfile import Dashboard
from .verdicts import measure_states

FIX_KINDS = {
    "dashboard_fix": "fix the dashboard",
    "cube_fix": "fix Cube",
    "source_fix": "fix the source data",
}


def _measures(
    d: Dashboard, result: dict, current: dict[str, str] | None
) -> dict[str, str]:
    """Each measure's state from every run's sheet entries, not only the last.

    `current` is each sheet's state among entries whose fingerprints still
    hold (`results.current_states`); without it every entry counts.
    """
    if current is None:
        current = {n: e["state"] for n, e in (result.get("entries") or {}).items()}
    return measure_states(d, current)


def _passing(measures: dict[str, str]) -> str:
    n = sum(s == "pass" for s in measures.values())
    return f"{n} of {len(measures)} measures pass"


def docs_page(d: Dashboard, result: dict, current: dict[str, str] | None = None) -> str:
    """Return the dashboard's published page, in plain words."""
    state = "Validated" if result.get("validated") else "Not validated yet"
    checked = str(result.get("checked_at", ""))[:10]
    measures = _measures(d, result, current)
    lines = [
        f"# {d.key}: does Cube match the dashboard?",
        "",
        f"**{state}** (checked {checked}). {result.get('confidence_line', '')}",
        "",
        f"{_passing(measures)}, each checked on every sheet that shows it.",
        "",
        "Validated means every formula on the dashboard matches Cube's, and the "
        "numbers match: every default cell and every filter value exactly, plus a "
        "random sample of filter combinations.",
        "",
        "## Where Cube differs on purpose",
        "",
    ]
    deliberate = [r for r in d.rules if r.kind == "deliberate"]
    lines += [f"- {r.text}" for r in deliberate] or ["- None."]
    lines += ["", "## Fixes in progress", ""]
    fixes = [r for r in d.rules if r.kind in FIX_KINDS]
    lines += [f"- {r.text} ({FIX_KINDS[r.kind]})" for r in fixes] or ["- None."]
    lines += ["", f"## Waiting on {d.owner_role}", ""]
    questions = [r for r in d.rules if r.kind == "owner_question"]
    lines += [f"- {r.text}" for r in questions] or ["- None."]
    lines += ["", "## Measures", "", "| Measure | State |", "| --- | --- |"]
    lines += [f"| {m} | {state} |" for m, state in measures.items()]
    return "\n".join(lines) + "\n"


def ai_context(d: Dashboard) -> dict[str, str]:
    """Draft one `ai_context` note per Cube member, from the deliberate rules."""
    by_sheet = {s.name: s for s in d.sheets if not s.skip}
    notes: dict[str, list[str]] = {}
    for r in d.rules:
        if r.kind != "deliberate":
            continue
        for name in r.sheets:
            sheet = by_sheet.get(name)
            if sheet is None:
                continue
            member = sheet.cube_query["measures"][0]
            if r.text not in notes.setdefault(member, []):
                notes[member].append(r.text)
    return {
        member: f"Differs from {d.key} on purpose: " + " ".join(texts)
        for member, texts in notes.items()
    }


def asana_text(
    d: Dashboard, result: dict, current: dict[str, str] | None = None
) -> str:
    """Draft the Asana dashboard task's update."""
    state = "validated" if result.get("validated") else "not validated yet"
    checked = str(result.get("checked_at", ""))[:10]
    return (
        f"cube-match, {checked}: {d.key} is {state}; "
        f"{_passing(_measures(d, result, current))}. "
        f"{result.get('confidence_line', '')}"
    )
