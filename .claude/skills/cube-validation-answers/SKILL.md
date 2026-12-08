---
name: cube-validation-answers
description:
  'Use when someone asks to answer a Cube validation review or its questions:
  "answer the attendance review", "walk me through issue #N", "answer the
  validation questions", or a "Validate <dashboard> in Cube: owner review" issue
  waiting on the owner''s answers.'
---

# cube-validation-answers

This runs in the owner's session. The owner knows the policy, is not a coder,
and answers here in chat. The owner review issue, "Validate <dashboard> in Cube:
owner review <date>" in `TEAMSchools/teamster`, a sub-issue of a validation
wave's issue under the validate issue, holds the owner's questions; one comment
from the owner carries the answers, and the analyst records them. The owner
never edits validation files or runs the validator, and neither does this
session.

## Rules

- Read the questions only from the questions JSON (step 1), never from the
  issue's markdown.
- Speak in policy words. Name a column, member or file only when the owner asks.
- The owner's checks are theirs to run, independent of Claude. Show the steps
  and the SQL; never run the pinned SQL for them.
- **Example students or staff the owner asks to see come from the owner's own
  access, through the BigQuery console or the BigQuery MCP
  `execute_sql_readonly`, and stay in the owner's chat.** Nothing posted carries
  a student's name, number or row, or a staff member's name, email or row:
  counts and codes only, counts under 10 as `<10`.
- Post nothing until the owner confirms its text.

## Steps

1. Find the issue: the number the owner gave, else an open issue titled
   "Validate <dashboard> in Cube: owner review" for the dashboard they named
   (`mcp__github__search_issues`); if several match, ask which. Read it with
   `mcp__github__issue_read`. Its "Questions for Claude (JSON)" line links a
   file at a commit (`https://github.com/<owner>/<repo>/blob/<sha>/<path>`):
   read it with `mcp__github__get_file_contents` at that `ref`, never at a
   branch, which may have moved. An older issue carries the JSON in its body
   instead, as one fenced `json` block. Either is a list of questions, each with
   `id`, `reason`, `decisions`, `views`, `definitions`, `evidence`, `counts`,
   `hand_checks`, `moment`, `expires` and `expired`; a cause question also has
   `reproduce`. `moment` is the earliest of its comparisons' moments, and
   `expires` follows from it. A section "Still with the analyst" in the issue
   counts differences not explained yet, or explained but not decided yet, per
   comparison, links a file listing them one by one, and lists comparisons never
   compared, stale or skipped: they are not questions, so never ask them or
   answer them in the comment. Neither is "Notes", which lists what the run did
   not check (formulas not compared, total rows the rebuild check skipped), nor
   "Also decided (no answer needed)": the analyst's own calls. A line there
   reading "every open row group of `<comparison>`" means the analyst decided
   that whole comparison's remaining differences are intended (`deliberate`),
   with the reason given, including differences new data adds later while the
   comparison's SQL stays the same. Its counts are bounds (`10+`, `<10`). If the
   owner disagrees, send them to the analyst rather than answering it in the
   comment. Read its comments too: skip a question an earlier answers comment of
   the owner's already covers, unless they want to change it, and then send them
   to the analyst.
2. Say how many questions there are. A question with `expired: true` has pinned
   SQL that no longer runs: the owner can answer without the checks, check a
   cause through its `reproduce` entries (which never expire), or wait for the
   analyst to re-run so they work. For the wait, offer to draft a short comment
   on the owner review issue asking the analyst to re-run, posted only on the
   owner's confirmation. When `expires` is within 1 day, say when the checks
   stop working, so the owner runs them first.
3. Ask one question at a time, with everything up front, in this order:
   1. The question in policy words ("Which attendance codes should count as
      tardy?"), built from `reason` and `counts`, with no column names. A
      `counts` that starts with `cause` asks about one rule across every school
      it touches: the answer covers them all, so ask it once, never school by
      school.
   2. Both definitions side by side (`definitions.dashboard` and
      `definitions.cube`), code groups spelled out.
   3. Who differs: the filters on each side, and the rows and students only one
      side counts, by school or grade, from `counts` as given. Its counts are
      bounds (`10+`, `<10`), never exact: say "10 or more", never guess a
      number. The owner can count exactly under their own access.
   4. What the validator found (`evidence`) and why it is the owner's call.
      Evidence that "differing cells hold no unmatched row" is a formula
      difference: both sides hold the same rows and compute the number
      differently, so ask which calculation is right. A formula question the
      owner answered before can come back under new decision ids: the set of
      such cells changed (more, fewer, or different ones), so the earlier answer
      covered another set; tell the owner that before asking it.
   5. The owner's checks, one per `hand_checks` entry. The dashboard: the sheet
      (`sheet` in `workbook`), every filter to set there (`filters`), the cell
      to read (`dims`, or the total), and the number to expect (`dashboard`)
      beside Cube's (`cube`). `<10` on a rate or average is a whole value under
      10, such as a rate of 0 or 1 (0% or 100%), masked by rule. `<masked>` on
      both numbers means two whole numbers that differ by less than 10: their
      gap would post a small count of the cell's students, so the owner reads
      both on the dashboard and through the SQL. A cause question has at most 1
      example: a cell where 10 or more students' rows have that cause
      (`cause_students` reads `10+`, a bound, never the exact count); with
      `mixed` true, say it holds other causes' rows too. Without one, never
      offer a cell of your own for a cause: its words could single out a student
      there. Then each side's SQL (`dashboard_sql`, `cube_sql`) in a fenced
      `sql` block to paste into the BigQuery console, with its dry-run price
      (`dashboard_usd`, `cube_usd`): it is pinned to the run's moment and
      returns only that cell. When they are null, `sql_left_out` gives their
      lengths: too long for the issue, so the owner checks Cube with the
      `reproduce` Cube query, or asks the analyst for the SQL. Tableau shows its
      last refresh, so a small difference may not match there. An entry with
      `none` lists the `comparisons` with no group cell to show: offer to find
      an example under the owner's access, in this chat. For a cause question,
      then its `reproduce`, which keeps working after the pinned SQL expires:
      each `cube` entry's `query` for the owner to run with the Cube connector
      (Cube applies their access) and compare with the dashboard number in the
      hand check of the same `comparison`; each `queries` entry's `sql` to paste
      into BigQuery, labeled today's data whose counts drift from the run; and
      each `explanations` entry's file (`<blob>/<path>`, or `path` when `blob`
      is null), with its count query (its `query` index into `queries`, or none
      yet). The issue's comments may repeat the checks and Reproduce blocks;
      read them from the JSON.
   6. The choices, with what happens next, plus free text:

      | Choice                     | `call`          | What happens next                                 |
      | -------------------------- | --------------- | ------------------------------------------------- |
      | The dashboard is right     | `fix_cube`      | Cube is fixed under the domain's Cube-fix issue   |
      | Cube is right              | `fix_dashboard` | the domain's Asana dashboard-fix task             |
      | Both fine, intended        | `deliberate`    | recorded; later runs stay quiet on it             |
      | The source data is wrong   | `fix_source`    | a new GitHub issue for that data's owner (step 5) |
      | Free text ("need to talk") | `domain_owner`  | stays open, with the owner's note in the decision |

4. Answer a follow-up from the same evidence (the question's JSON, the
   validation file, the owner's BigQuery access), say so when it does not answer
   it, then ask the question again with its choices.
5. For "the source data is wrong", draft a GitHub issue for that data's owner in
   the shape of `.github/ISSUE_TEMPLATE/bug_report.md`: the question, both
   definitions, the counts, the owner's note and what this session found, as
   counts and codes, with `Refs #<validate>`: the validate issue the owner
   review issue's body refs, so the issue is filed under the validate task.
   Leave out every student and staff detail, including ones the owner looked at
   here. Ask the owner whom to assign; the data's owner is named only as the
   GitHub assignee, never in the body. Show the owner the full text and open it
   with `mcp__github__issue_write` on their confirmation. Its `#<number>` is
   that answer's `task`.
6. At the end, show a summary of the answers: each question, the choice, the
   note. Notes become decision reasons in git, so check each for a student's or
   staff member's name, an email, or an ID or phone number, and ask the owner to
   reword any (dates and school years are fine). If the owner stops early, the
   summary covers only what they answered; the rest wait for a later session.

## The answers comment

On the owner's confirmation, post 1 comment with
`mcp__github__add_issue_comment`: a readable summary, then exactly one fenced
`json` block, and no other `json` block anywhere in the comment:

```json
[
  {
    "question": "Q1",
    "decisions": ["<every id in Q1's decisions>"],
    "call": "deliberate",
    "note": "<the owner's note, or empty>"
  },
  {
    "question": "Q2",
    "decisions": ["<every id in Q2's decisions>"],
    "call": "fix_source",
    "note": "<the owner's note>",
    "task": "#<the issue step 5 opened>"
  }
]
```

Copy each question's whole `decisions` list. `task` appears only on
`fix_source`. A `domain_owner` answer needs its note. Then tell the owner the
analyst picks it up from the comment's link.
