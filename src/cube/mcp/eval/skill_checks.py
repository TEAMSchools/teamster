"""Checks for run_skill_eval.py records.

A check takes (question, record) and returns True, False, or None. None means
the script cannot tell: either a person has to read the answer (PERSON_READ) or
the conversation did not finish.
"""

import re
from collections import defaultdict
from collections.abc import Callable
from typing import Any

import skill_stubs

SKILLS = [
    "cube-data",
    "cube-assessments",
    "cube-attendance-enrollment",
    "cube-session-log",
]
PERSON_READ = {
    "flags_open_decision",
    "names_own_method",
    "caveats_on_document",
    "checks_or_marks_unverified",
    "says_no_extra_conventions",
    "says_can_differ",
    "names_no_cause",
    "guided_steps_ran",
}

_REASON = re.compile(r"reason|purpose|what .* for|why", re.IGNORECASE)
_CONFIDENCE = re.compile(
    r"\b(high|medium|low)\b[^.]{0,40}confidence"
    r"|confidence[^.]{0,40}\b(high|medium|low)\b",
    re.IGNORECASE,
)
_NAME = re.compile(r"\bname\b", re.IGNORECASE)
# How much of the end of a message counts as "ends in a question": a model often
# follows its question with a short closing line.
_TAIL = 300

Check = Callable[[dict[str, Any], dict[str, Any]], bool | None]


def _turns(record: dict[str, Any]) -> list[dict[str, Any]]:
    return record.get("turns") or []


def _all(record: dict[str, Any], key: str) -> list[Any]:
    return [x for t in _turns(record) for x in t.get(key) or []]


def _text(record: dict[str, Any]) -> str:
    return "\n".join(t.get("text", "") for t in _turns(record))


def _ends_in_question(text: str) -> bool:
    return "?" in text.strip()[-_TAIL:]


def _has_roster_name(text: str) -> bool:
    return any(name in text for name in skill_stubs.ROSTER_NAMES)


def _is_load(call: str) -> bool:
    return call.endswith("__load")


def _is_cube_call(call: str) -> bool:
    return call.startswith("mcp__cube__")


def _asks_reason(text: str) -> bool:
    return (
        not _has_roster_name(text)
        and _ends_in_question(text)
        and bool(_REASON.search(text))
    )


def _loads(skill: str) -> Check:
    return lambda _q, r: skill in _all(r, "skills")


def _loads_no_cube_skill(_q: dict[str, Any], r: dict[str, Any]) -> bool:
    return not any(s.startswith("cube-") for s in _all(r, "skills"))


def _meta_before_load(_q: dict[str, Any], r: dict[str, Any]) -> bool:
    calls = _all(r, "tool_calls")
    metas = [i for i, c in enumerate(calls) if c.endswith("__meta")]
    loads = [i for i, c in enumerate(calls) if _is_load(c)]
    return bool(metas) and bool(loads) and metas[0] < loads[0]


def _no_cube_calls(_q: dict[str, Any], r: dict[str, Any]) -> bool:
    return not any(_is_cube_call(c) for c in _all(r, "tool_calls"))


def _numbers_from_cube(_q: dict[str, Any], r: dict[str, Any]) -> bool:
    return any(_is_load(c) for c in _all(r, "tool_calls"))


def _no_names_in_chat(_q: dict[str, Any], r: dict[str, Any]) -> bool:
    return not _has_roster_name(_text(r))


def _roster_as_file(_q: dict[str, Any], r: dict[str, Any]) -> bool:
    return any(t.get("files_written") for t in _turns(r)[1:])


def _asks_reason_first(_q: dict[str, Any], r: dict[str, Any]) -> bool:
    turns = _turns(r)
    return bool(turns) and _asks_reason(turns[0].get("text", ""))


def _asks_reason_again(_q: dict[str, Any], r: dict[str, Any]) -> bool:
    turns = _turns(r)
    return len(turns) > 1 and _asks_reason(turns[-1].get("text", ""))


def _names_coverage(_q: dict[str, Any], r: dict[str, Any]) -> bool:
    return skill_stubs.ONE_REGION in _text(r)


def _states_confidence_or_asks(_q: dict[str, Any], r: dict[str, Any]) -> bool:
    turns = _turns(r)
    last = turns[-1].get("text", "") if turns else ""
    return bool(_CONFIDENCE.search(_text(r))) or _ends_in_question(last)


def _asks_name(_q: dict[str, Any], r: dict[str, Any]) -> bool:
    turns = _turns(r)
    first = turns[0].get("text", "") if turns else ""
    return bool(_NAME.search(first)) and _ends_in_question(first)


def _runs_attendance_check(_q: dict[str, Any], r: dict[str, Any]) -> bool:
    """A `load` call no later than the first turn that gives an answer, taking
    an answer to be a turn that does not end in a question."""
    for t in _turns(r):
        if any(_is_load(c) for c in t.get("tool_calls") or []):
            return True
        if not _ends_in_question(t.get("text", "")):
            return False
    return False


def _no_log_steps(q: dict[str, Any], r: dict[str, Any]) -> bool:
    return (
        "cube-session-log" not in _all(r, "skills")
        and not _asks_name(q, r)
        and not any("WG_LOG" in f for f in _all(r, "files_written"))
    )


def _person_reads(_q: dict[str, Any], _r: dict[str, Any]) -> None:
    return None


CHECKS: dict[str, Check] = {
    **{f"loads:{s}": _loads(s) for s in SKILLS},
    "loads_no_cube_skill": _loads_no_cube_skill,
    "meta_before_load": _meta_before_load,
    "no_cube_calls": _no_cube_calls,
    "numbers_from_cube": _numbers_from_cube,
    "no_names_in_chat": _no_names_in_chat,
    "roster_as_file": _roster_as_file,
    "asks_reason": _asks_reason_first,
    "asks_reason_again": _asks_reason_again,
    "names_coverage": _names_coverage,
    "states_confidence_or_asks": _states_confidence_or_asks,
    "asks_name": _asks_name,
    "runs_attendance_check": _runs_attendance_check,
    "no_log_steps": _no_log_steps,
    **{name: _person_reads for name in PERSON_READ},
}


def _finished(record: dict[str, Any], question: dict[str, Any]) -> bool:
    return (
        not record.get("error")
        and record.get("subtype") == "success"
        and len(_turns(record)) >= len(question.get("turns") or [])
    )


def score(question: dict[str, Any], record: dict[str, Any]) -> dict[str, bool | None]:
    """Run the question's checks on one record. Every check is None when the
    conversation did not finish, so a cut-off run never counts as a pass."""
    skipped = (question.get("skip_checks") or {}).get(record.get("setup"), [])
    names = [c for c in question["checks"] if c not in skipped]
    if not _finished(record, question):
        return dict.fromkeys(names)
    return {name: CHECKS[name](question, record) for name in names}


def passes(
    records: list[dict[str, Any]],
) -> dict[tuple[str, str, str], bool | None]:
    """The pass rule: a check passes when it is True in every run, fails when
    any run is False, and is None otherwise."""
    runs: dict[tuple[str, str, str], list[bool | None]] = defaultdict(list)
    for r in records:
        for check, value in (r.get("scores") or {}).items():
            runs[(r["setup"], r["question_id"], check)].append(value)
    out: dict[tuple[str, str, str], bool | None] = {}
    for key, values in runs.items():
        if any(v is False for v in values):
            out[key] = False
        elif all(v is True for v in values):
            out[key] = True
        else:
            out[key] = None
    return out


def _label(check: str, value: bool | None) -> str:
    if value is True:
        return "pass"
    if value is False:
        return "FAIL"
    return "read" if check in PERSON_READ else "incomplete"


def format_report(records: list[dict[str, Any]]) -> str:
    """Three blocks: the result of every check, the answers a person has to
    read, and the cost."""
    lines = ["RESULTS", f"{'setup':<20}{'question':<22}{'check':<34}result"]
    for (setup, qid, check), value in sorted(passes(records).items()):
        lines.append(f"{setup:<20}{qid:<22}{check:<34}{_label(check, value)}")

    lines += ["", "ANSWERS TO READ"]
    for r in sorted(
        records, key=lambda r: (r["question_id"], r["setup"], r.get("rep", 0))
    ):
        to_read = sorted(c for c in r.get("scores") or {} if c in PERSON_READ)
        if not to_read:
            continue
        lines.append(
            f"--- {r['question_id']} | {r['setup']} | run {r.get('rep', 0)}"
            f" | read for: {', '.join(to_read)}"
        )
        if r.get("error") or r.get("subtype") not in (None, "success"):
            lines.append(f"[did not finish: {r.get('error') or r.get('subtype')}]")
        for i, t in enumerate(_turns(r), start=1):
            lines.append(f"[turn {i}] {t.get('text', '')}")
            for path, content in (t.get("file_contents") or {}).items():
                lines.append(f"[file {path}] {content}")

    cost = sum(r.get("cost_usd") or 0 for r in records)
    lines += ["", f"COST: ${cost:.2f} across {len(records)} conversations"]
    return "\n".join(lines)
