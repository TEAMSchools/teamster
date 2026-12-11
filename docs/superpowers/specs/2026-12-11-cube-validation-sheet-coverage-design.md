# Cube validation: sheet coverage

Short design. Approved 2026-12-11 (approach B). Refs #6716; built in PR #6744.

## Intent

Every published sheet of a dashboard needs a comparison, or a recorded reason it
has none. DDI's validation file covered about 10 of about 40 published sheets:
it predates cube-builder's sheet map, and nothing in validation checked
coverage. The Asana `validated` tag then read "Cube matches the dashboard" for
members that were compared on 1 sheet only.

- Goal: `validate` names every published sheet with no comparison and no
  recorded reason, and the Asana `validated` tag waits until there are none.
- Non-goals: deciding what a sheet's comparison should be; checking sheets the
  server does not publish; attributing a gap to specific members.
- Anti-goal: a check that blocks `validate` or its verdicts. Coverage reports
  and gates the Asana tag only, like the deployed check reports only.

## Approaches

- A. Report only in `validate`. Cheapest; the Asana tag can still overstate.
- **B. Report and gate (picked).** A, plus the verdicts carry coverage and
  `asana_sync.py` withholds `validated` while a published sheet is uncovered or
  coverage was never checked. Touches `verdicts.py` (approved).
- C. `asana_sync.py` asks Tableau itself. Dropped: it needs Tableau credentials
  in the sync and a second copy of the logic.

## Design

1. **Unit.** The published worksheets of every workbook the dashboard's
   comparisons name. The dashboard is every validation file sharing the file's
   `asana_dashboard` (the file alone when it has none). Published:
   `tableau.published_sheets(twb, views)`, narrowed to the workbook's
   `<worksheet>` names (dashboards and stories are not sheets).
2. **Covered.** A sheet is covered when any comparison in the dashboard's files
   names it, whatever its `confirmed` (an off comparison carries its own
   reason), or when the file's new optional top-level `not_compared:` list names
   it: a list of `{sheet, why}`, `why` required and non-empty. A `not_compared`
   sheet that is not published, or that a comparison also names, prints as a
   stale entry, never a refusal, so every file keeps loading.
3. **Saved.** `validate` signs in to Tableau once (before the sort step, so the
   verdicts that step writes carry this check), and writes
   `<cache_root>/<key>/coverage.json`: when it was checked and each workbook's
   published worksheets. It prints `Sheets not covered: N` and 1 line per sheet,
   or `Every published sheet is covered.` Any error prints
   `Sheets not checked: <why>` and the command goes on.
4. **Gaps are computed, not stored.** Gaps = saved published worksheets minus
   what the dashboard's files cover today. So a comparison added after the check
   clears its sheet without another Tableau call, and a removed one reopens it.
5. **Verdicts.** `verdicts.build` adds `sheets`:
   `{"checked": <iso>, "not_covered": [...]}` from the saved coverage, or `null`
   when the file has none. Written on every verdict write (sort, decide,
   record-answers, reapply), which read the saved file and need no Tableau.
6. **Asana.** `want_validated` counts a dashboard toward `covered` only when its
   verdicts' `sheets` is not null and `not_covered` is empty, on every file of
   that dashboard. The report names the dashboard and its uncovered sheet count,
   beside the failing-member list.
7. **Docs.** The runbook's done condition adds "no sheet left uncovered"; the
   guide carries the why (measure-first files missed sheets) and the
   `not_compared` key; cube-builder's sheet map points at it.

## Left to the builder

- Where the coverage helpers live (`validate.py` or a new `coverage.py`).
- Message wording beyond the lines above.
- Test layout: one test per rule, no CLI-level copy of a rule.
