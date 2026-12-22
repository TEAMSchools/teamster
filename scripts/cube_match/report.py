"""The run's report for the terminal, and its masked result file.

The terminal report may name schools, cells and cluster shapes. The result file
is committed: it holds counts only, with counts under 10 masked as `<10`, and
no cell keys or students.
"""

from __future__ import annotations

from .run import RunResult


def mask(n: int) -> int | str:
    """Return a count safe to commit: under 10 (but not 0) reads `<10`."""
    return "<10" if 0 < n < 10 else n


def category(why: str) -> str:
    """Return a fixed category for a "not checked" reason, safe to commit.

    The full message can carry a value from a query, so it stays in the
    terminal report.
    """
    text = why.lower()
    if text == "not in the dashboard file":
        return text
    if "rollup" in text:
        return "Cube used a rollup"
    if "cube" in text:
        return "Cube error"
    if "tableau" in text or "session" in text:
        return "Tableau error"
    if "bigquery" in text or "400" in text or "403" in text or "query" in text:
        return "warehouse error"
    return "error"


def _rows_ok(name: str, s: dict, r: RunResult) -> bool:
    """An empty side passes only when a rule explains every one of its cells.

    Cube can rightly have no rows (no student has the measure yet) while the
    dashboard shows a group Cube lacks; a recorded rule covers that. A sheet
    empty on both sides compared nothing, so it never passes.
    """
    if not s["no_dashboard_rows"] and not s["no_cube_rows"]:
        return True
    if s["no_dashboard_rows"] and s["no_cube_rows"]:
        return False
    return r.unexplained.get(name, 1) == 0


def validated(r: RunResult) -> bool:
    """Whether the run supports "validated": nothing unexplained, nothing stale."""
    served_ok = all(s.differing == 0 or s.lag_explains for s in r.served)
    rows_ok = bool(r.default) and all(
        _rows_ok(name, s, r) for name, s in r.default.items()
    )
    return (
        r.steps_reached == 7
        and not r.not_checked
        and not r.to_reconfirm
        and not r.no_formulas
        and rows_ok
        and served_ok
        and not any(r.unexplained.values())
        and not any(v for f in r.filters.values() for v in f.values())
        and r.combos_checked >= r.combos_target
        and r.combos_differing == 0
        and r.matching_hidden == 0
        and all(res.in_range for res in r.rules)
    )


def render(r: RunResult) -> str:
    """Return the full report for the terminal; local only, never posted as is."""
    lines = [
        f"# {r.dashboard} against {r.target}, {r.started}",
        f"{'VALIDATED' if validated(r) else 'NOT VALIDATED'} - {r.confidence_line}",
        f"Took {r.seconds}s; billed {r.bytes_billed / 1e9:.2f} GB; reached step "
        f"{r.steps_reached} of 7.",
        "",
    ]
    if r.skipped:
        lines.append("## Sheets left out")
        lines += [f"- {name}: skipped ({why})" for name, why in r.skipped]
        lines.append("")
    if r.no_formulas:
        lines.append("## Sheets with no confirmed formulas")
        lines += [f"- {name}" for name in r.no_formulas]
        lines.append("")
    if r.to_reconfirm:
        lines.append("## Formulas to reconfirm")
        lines += [f"- {f.number}: {f.dashboard} / {f.cube}" for f in r.to_reconfirm]
        lines.append("Current member fingerprints, to record once reconfirmed:")
        lines += [f"- {m}: {fp}" for m, fp in sorted(r.fingerprints.items())]
        if r.workbook_published:
            lines.append(f"Record workbook_published: {r.workbook_published}")
        lines.append("Current sheet fingerprints, to record as workbook_fingerprint:")
        lines += [f"- {n}: {fp}" for n, fp in sorted(r.sheet_fingerprints.items())]
        lines.append("")
    lines.append("## Default cells")
    for sheet, s in r.default.items():
        lines.append(
            f"- {sheet}: {s['match']} match, {s['differ']} differ, "
            f"{s['dashboard_only']} dashboard only, {s['cube_only']} Cube only, "
            f"{s['zero_vs_blank']} 0 vs blank"
            + ("; no dashboard rows" if s["no_dashboard_rows"] else "")
            + ("; no Cube rows" if s["no_cube_rows"] else "")
        )
    lines += ["", "## Filters"]
    for sheet, checked in r.filters.items():
        for caption, differing in checked.items():
            lines.append(
                f"- {sheet}, every {caption}: {differing} cells differ unexplained"
            )
        for caption in r.missing_in_cube.get(sheet, []):
            lines.append(f"- {sheet}: Missing in Cube: {caption}")
    if r.pruned:
        lines += ["", "## One-year pruning"]
        for sheet, used in sorted(r.pruned.items()):
            lines.append(
                f"- {sheet}: pruned to one year, proven equal at the default"
                if used
                else f"- {sheet}: pruned to one year gave different cells at the "
                "default, so this sheet ran unpruned"
            )
    lines += ["", "## Served numbers"]
    for s in r.served:
        note = ""
        if s.differing:
            note = " (rollup refresh lag)" if s.lag_explains else " (counts)"
        lines.append(f"- {s.sheet}: {s.differing} served cells differ from logic{note}")
    lines += [
        "",
        "## Combinations",
        f"- {r.combos_checked} of {r.combos_target} combinations checked, "
        f"{r.combos_redrawn} redrawn for fewer than 10 students, "
        f"{r.combos_differing} differ unexplained",
    ]
    if r.combos_small:
        lines.append(
            f"- {r.combos_small} not checked: still fewer than 10 students after "
            "5 redraws on their sheet. Validated needs every combination checked; "
            "map another filter on that sheet so its pairs hold more students"
        )
    lines += [
        "",
        "## Rules",
    ]
    for res in r.rules:
        flag = "" if res.in_range else " (OUTSIDE its expected range)"
        lines.append(
            f"- {res.rule}: {res.students} students, explains {res.cells_explained} "
            f"cells{flag}"
        )
    if r.details:
        lines += ["", "## Filter values and combinations that differ"]
        for x in r.details:
            key = ", ".join(str(v) for v in x["key"]) or "the number"
            lines.append(
                f"- {x['sheet']}, {x['where']}: {key}: dashboard {x['dashboard']}, "
                f"Cube {x['cube']}"
            )
    lines += ["", "## Unexplained"]
    for c in r.clusters:
        d = c["drill"]
        lines.append(
            f"- {c['sheet']}: {c['label']} ({c['cells']} cells): "
            f"{d['dashboard_only']} dashboard only, {d['cube_only']} Cube only, "
            f"{d['value_differs']} value differs; sample {d['sample']}"
        )
    lines += [
        "",
        f"## Matching cells drilled: {r.matching_checked}, "
        f"{r.matching_hidden} hide a student-level difference",
    ]
    if r.cost_by:
        lines += ["", "## Cost by step"]
        lines += [
            f"- {step}: {n / 1e9:.1f} GB"
            for step, n in sorted(r.cost_by.items(), key=lambda kv: -kv[1])
        ]
    if r.not_checked:
        lines += ["", "## Not checked"]
        lines += [f"- {where}: {why}" for where, why in r.not_checked]
    return "\n".join(lines) + "\n"


def result_json(r: RunResult) -> dict:
    """Return the result file's content: counts only, masked, no keys or students."""
    return {
        "dashboard": r.dashboard,
        "asana_dashboard": r.asana_task,
        "cube_host": r.cube_host,
        "members": r.members,
        "target": r.target,
        "checked_at": r.started,
        "validated": validated(r),
        "confidence_line": r.confidence_line,
        "seconds": r.seconds,
        "gb_billed": round(r.bytes_billed / 1e9, 2),
        "steps_reached": r.steps_reached,
        "formulas_to_reconfirm": [f.number for f in r.to_reconfirm],
        "sheets": {
            name: {
                "default": {
                    k: bool(v) if k.startswith("no_") else mask(v)
                    for k, v in summary.items()
                },
                "filters": {k: mask(v) for k, v in r.filters.get(name, {}).items()},
                "missing_in_cube": r.missing_in_cube.get(name, []),
                "unexplained": mask(r.unexplained.get(name, 0)),
                "clusters": sum(c["sheet"] == name for c in r.clusters),
            }
            for name, summary in r.default.items()
        },
        "served": [
            {
                "sheet": s.sheet,
                "differing": mask(s.differing),
                "lag_explains": s.lag_explains,
            }
            for s in r.served
        ],
        "combinations": {
            "checked": r.combos_checked,
            "redrawn": r.combos_redrawn,
            "too_small": r.combos_small,
            "differing": mask(r.combos_differing),
            "exhaustive": r.exhaustive,
        },
        "rules": [
            {
                "id": res.rule,
                "students": mask(res.students),
                # An in-range flag beside a masked count would narrow it.
                "in_range": res.in_range if res.students >= 10 else None,
                "cells_explained": res.cells_explained,
            }
            for res in r.rules
        ],
        "matching": {"checked": r.matching_checked, "hidden": mask(r.matching_hidden)},
        "not_checked": [{"where": w, "why": category(why)} for w, why in r.not_checked],
    }
