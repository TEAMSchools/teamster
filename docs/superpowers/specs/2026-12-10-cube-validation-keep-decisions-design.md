# Cube validation decisions that hold through unchanged causes: design

Issue: #6716, proposals 1 and 2. Proposals 3 (one `validate` command) and 4 (a
thinner skill) come later, so the PR says `Refs #6716` and the issue stays open.

## Intent

Validating a dashboard again is slow even when nothing about its differences
changed. A decision is tied to the exact compiled SQL of both sides, so a dbt
refactor, a Cube model change or a `scope` edit sends it back to "re-confirm". A
formula decision is also tied to its exact set of cells.

On the DDI Suite revalidation, one `scope` edit forced 49 cause decisions to be
deleted and decided again. All 49 were owner answers, which the validator cannot
re-approve. 32 came back with the same comparison, side and words. The file went
from 68 owner-answered decisions to 19, because a re-decided decision carries no
`answer:`.

The SQL tie guards against an approval quietly outliving the logic it approved.
For a cause decision, the stored explanation already guards that: every `sort`
runs it again, and an item whose rows it stops explaining returns to
`investigate`. This design moves each decision onto the guard that fits it.

## Goals

- A cause decision holds while its stored explanation still explains every row
  filed under its cause. An upstream SQL change alone re-opens nothing.
- An owner's answer on a cause decision carries through the same way.
- A formula decision holds while the difference is of a kind it covered and
  neither side's formula changed.
- One rule when a cause or formula decision reads re-confirm, whoever made the
  call: the analyst approves the item again, and nothing is deleted by hand.
- The file says who made each call, for formula decisions as well as cause
  decisions.
- `sort` shows how each decided cause's row count and each formula item's cell
  count moved since the previous sort.
- Every decision in an existing validation file loads without an edit.

## Non-goals

- The `validate` command and the thinner skill (proposals 3 and 4).
- Restoring the `answer:` keys the DDI revalidation already lost.
- Any change to `group`, `all_groups`, `missing_cut` or `missing_filter`
  decisions.
- Any change to the provenance gates from #6704 (`verdicts.not_production`,
  `sorted_elsewhere`, `formula_checked_elsewhere`). They decide which Cube may
  vouch for a run, not which decisions hold.

## Anti-goals

- A decision that stands after its cause changed, with nothing on screen to show
  it.
- A validator that rewrites committed decisions on its own. Only `decide`,
  `record-answers` and a hand edit change the `decisions:` block.
- A count in anything committed or posted that is not already there today.

## Constraints

- 1 validation file is on `main`: `src/cube/validation/ddi_suite.yml` (111
  decisions: 61 cause, 19 of them owner-answered, 41 missing filter, 6 formula,
  3 `all_groups`). The Literacy files are still on
  `cristinabaldor/test/claude-lit-dashboard-validation` (2 files, 5 decisions
  each, no formula decision). "Keeps loading" is tested against all 3.
- `answer:` is allowed only on a cause decision. An owner's answer on a formula
  decision rewrites its call and leaves no marker.
- `decide` re-approves in place only a cause decision or a comparison decision.
  For any other decision it refuses an id the file already has. The owner's
  session also skips a question whose decision id an earlier answers comment
  named, so a formula decision that is asked again needs a new id.
- `decide`, `reapply`, `ask-owner` and `record-answers` run offline. Whatever a
  decision is checked against must be in the saved run or the validation file.
- Exact counts may appear in the terminal and in `sort.json`. They never reach
  `evidence_posted`, a review file, a decision or a verdict file.

## How a decision holds today

- A cause decision records `fingerprints: {cube, dashboard, explanation}`.
  `decisions.cause_state` returns `sql` when either SQL fingerprint differs from
  the run's, `explanation` when the explanation changed the cause's rows, and
  `holds` otherwise. It has 3 callers: `decisions.apply`, `sort.mark_decided`
  and `answers.approved_decisions`.
- `answers.approved_decisions` re-approves a stale cause decision in place,
  unless it has an `answer:`. Then it refuses: "delete it to ask again".
- A formula decision records `{cube, dashboard, formula_cells}` and, when the
  formula check filed cells, `matched_only`. `decisions.apply` sends it to
  re-confirm when either SQL fingerprint differs or the digest of its cells
  does.
- A formula cell is 1 of 2 kinds. This doc names them for what the cell holds:
  - `all_rows_matched`: every row in the cell is on both sides, and the number
    differs anyway. `sort` prints these as "differing cells hold no unmatched
    row".
  - `not_all_rows_matched`: the cell also holds rows only one side has, and the
    formula check found it still differs once those are left out. `sort` prints
    these as "differing cells differ on matched rows".

## Approaches

### Cause decisions

One way fits: check the explanation fingerprint only.

Rejected: keep the SQL fingerprints and have `sort` rewrite them whenever the
explanation still explains every row. The result is the same, and the committed
file changes on every run.

### Formula decisions

- **A. Kinds plus `definitions:`.** The decision records the kinds it covered
  and a fingerprint of the comparison's `definitions:`. An edit to the Cube
  measure or the workbook calc goes unseen unless someone also edits
  `definitions:` by hand.
- **B. A plus a narrow formula fingerprint. Chosen.** The decision also records
  the Cube measure's own expression and the sheet's formula fingerprint. It
  re-opens when either formula is edited, and not on a dbt refactor or a `scope`
  edit. Both pieces exist already.
- **C. Keep the SQL tie, relax only the cell list.** Smallest change. Any
  upstream SQL change still re-opens every formula decision, which is most of
  what #6716 asks to stop.

The analyst picked B: a formula decision has no explanation behind it, so
without a formula fingerprint nothing notices that the formula itself changed.

## Design

### Cause decisions

- A cause decision holds when its `fingerprints.explanation` is the item's
  explanation fingerprint, or one of the cause's `unchanged` fingerprints. The
  `sql` state goes away, in all 3 callers.
- In `decisions.apply`, which runs with no sort at hand, a cause decision is
  listed under `causes` when it has an explanation fingerprint. The sort still
  says which items it decides.
- `decide` writes a new cause decision with `fingerprints: {explanation}` only.
  Nothing would read a SQL fingerprint on it.
- A decision that already has `cube` and `dashboard` keeps them. The loader
  accepts them and nothing reads them. No command rewrites the decision.
- The `explanation` state stays: a decision whose explanation moved its cause's
  rows reads re-confirm. _When a decision reads re-confirm_ says what the
  analyst does then. The refusal on an answered decision goes away.
- `sort` lists each cause decision whose cause no row carries in the run, under
  "No longer needed", the heading the result already uses for a decision that
  matches no group. Today such a decision surfaces only because its SQL changed.
  Without the SQL tie it would sit in the file unseen. A decision is listed only
  when both of these are true:
  - This sort ran every explanation of the decision's comparison on a current
    result. A sort narrowed with `--comparison`, or a comparison that is stale
    or skipped, names nothing.
  - The cause appears on no item of that comparison and on none of its `closed`
    groups. A cause that sits only on a group a `group` or `all_groups` decision
    closed still feeds `sort.check_closed`, so its decision is not listed.

  The line says what the run shows: "no rows carry this cause". It does not say
  "fixed", which the tool cannot know: a cause can also have no rows because the
  data has none this run, or because an explanation edit renamed it. For a
  `fix_` call the line adds the decision's task and "if the fix shipped, delete
  this decision". No command deletes the decision.

### Formula decisions

`decide` writes a formula decision with 4 fingerprints and no others:

| Key           | What it records                                                                             | Where it comes from                                            |
| ------------- | ------------------------------------------------------------------------------------------- | -------------------------------------------------------------- |
| `kinds`       | The kinds of formula cell the run held: `all_rows_matched`, `not_all_rows_matched`, or both | The run's formula difference and its `matched_only` count      |
| `measure`     | `sql_fingerprint` of the Cube measure's own expression                                      | `pipeline.measure_expression` on the measure-only compiled SQL |
| `sheet`       | The sheet's formula fingerprint: every calc the sheet depends on, and the sheet's filters   | The comparison's `rebuild_check.fingerprint`                   |
| `definitions` | A digest of the comparison's `definitions:` mapping; left out when it has none              | The validation file                                            |

`kinds` is one string, sorted and comma-joined, since `fingerprints` maps text
to text.

The decision holds while all of these are true:

- Every kind the run's formula difference holds is in `kinds`. A kind that went
  away re-opens nothing.
- `measure` equals the run's.
- `sheet` equals the comparison's current `rebuild_check.fingerprint`.
- `definitions`, when the decision has one, equals the digest of the
  comparison's current `definitions:`. A decision made while the comparison had
  none is not checked on them, so adding `definitions:` afterwards re-opens
  nothing. The runbook already says to write them before deciding.

Otherwise it goes to re-confirm, and the line says which check failed. After
this change that happens only when a formula, a kind or the definitions really
changed. _When a decision reads re-confirm_ says what the analyst does then.

The measure-only compiled query carries no filters, so a `scope` edit leaves
`measure` alone. That query is already compiled in `results._cell_diffs`.
`compare` saves the fingerprint in the comparison's result, so the offline
commands can read it. A result saved before the key existed has none: `decide`
refuses to write a formula decision from it, and a decision that needs it reads
re-confirm, both with "compare again".

With no formula difference in the run, the decision reads "no longer needed", as
today. The rule "read a formula decision's state only after a full `sort`"
stays: `compare` drops the formula check's cells until a `sort` files them
again.

`sheet` changes when a sheet filter changes, not only a calc. That re-opens the
formula decision. The same edit already forces a new `rebuild-sheet`, so it is
rare and never silent.

### Existing formula decisions

A formula decision with no `kinds` key was written under the old rule. It keeps
loading, and holds while both of these are true:

- Its `cube` and `dashboard` SQL fingerprints equal the run's. It has no formula
  fingerprint, so the SQL tie is the only guard it has.
- The run's kinds are within the kinds read from it: both kinds when
  `matched_only` is above 0, otherwise `all_rows_matched` only.

Its `formula_cells` digest is no longer compared, so a changed cell count alone
re-opens nothing. The loader keeps accepting `formula_cells` and `matched_only`.
`decisions.formula_cells_hash` and its callers go away.

When an old-rule decision reads re-confirm, it is re-approved like any other
(_When a decision reads re-confirm_). The rewritten decision carries the 4 new
fingerprints and none of the old keys. The DDI file has 6 old-rule formula
decisions. The reasons of 2 quote the owner, and nothing else marks them.

### When a decision reads re-confirm

One rule covers every cause and formula decision, whoever made the call: the
analyst approves the item again through `decide`. Nothing is deleted by hand.

- `decide` rewrites the decision's call, reason, task and fingerprints.
- The decision keeps its id, with one exception. When the new call is
  `domain_owner`, the decision takes the approved entry's new id. The owner's
  session skips a question an earlier answers comment of theirs covers, so a
  question that is asked again has to go out under an id the owner has not
  answered. `decide` makes the swap.
- The refusal "the owner answered `<id>` ...; delete it to ask again" goes away.
  It added steps and enforced nothing: after the delete, the analyst could
  decide the item with any call.
- The "To re-confirm" line and `decide`'s output say when the decision holds an
  owner's answer, and which call it was. The analyst then chooses knowingly:
  keep the call, change it, or ask again.

`answer:` records who made the call a decision holds now. It changes no rule.

- The loader accepts `answer:` on a formula decision as well as a cause
  decision.
- `record-answers` writes it on both. `ask-owner` asks such a decision no more,
  as today.
- An approved entry may say its call is the owner's, relayed by the analyst.
  `decide` then writes `answer:` with that call. Answers often arrive this way:
  the analyst asks the owner, then records the answer in a session.
- A re-approval whose entry does not say so drops `answer:`. The call is then
  the analyst's.
- Verdicts do not read it. A comparison passes or fails on each decision's call,
  as today.

The owner's session does not change.

The analyst first picked delete-and-new-id for every formula decision, then a
split by who answered, and settled on one rule: in practice the analyst is the
one who asks the owner and records the answer, so 2 rules described a difference
the work does not have.

### What `sort` shows

- For each decided cause, `sort` prints its row count beside the count in the
  previous sort when the 2 differ: the cause's words, the comparison, both
  counts. A cause that is new, or gone, since the previous sort is listed the
  same way.
- For each decided formula item it prints the cell count per kind, now and
  before, when they differ.
- `sort` rewrites `sort.json` in place, and a run folder is named for the file
  and the moment, so a second sort of one run shares its folder with the first.
  The previous counts are therefore read before the new file is written: from
  the `sort.json` this sort replaces, or, when the run folder has none, from the
  newest one in an earlier run folder of the same validation file and fact. With
  neither, nothing is printed.
- A formula decision that holds leaves no item in `sort.json`, so the per-kind
  cell counts need a key of their own there. The first sort after this change
  has no earlier counts for a formula item and prints none.
- These lines go to the terminal and to `sort.json` only. `evidence_posted`, the
  review files, decisions and verdicts do not change.

This is the guard that replaces the SQL tie for one case: an upstream change
drops rows for a new reason, and an old cause's predicate happens to match them.
The explanation still explains every row, so nothing re-opens. The count line is
where the analyst sees it.

### Wording

- `sort._STALE` loses `sql`.
- The result's "To re-confirm" heading stops saying "the SQL changed, or a
  formula difference's cells did". Each line names its own reason.
- Rule text that restates the old behavior is corrected where it stands: step 7
  of `.claude/skills/cube-validation/SKILL.md`, "Decisions" and "A formula
  difference" in `docs/guides/cube-validation.md`, and the comments on
  `Decision` in `config.py`. Search `.claude/` and `docs/guides/` for other
  copies before editing. The restructure of the skill is proposal 4.

## Testing and done

- Scope: one test per rule this design adds or changes, about 20 in all, written
  against the function that holds the rule (`decisions`, `answers`, `sort`,
  `config`). No second copy of a rule's test at the `cli` level. A test of
  behavior this design removes (the `sql` state, the `formula_cells` digest, the
  refusal on an answered decision) is deleted or rewritten, never kept beside
  its replacement.
- The rules to test, in `tests/scripts/cube_validation/`:
  - A cause decision holds through a changed SQL fingerprint, and goes to
    re-confirm when its explanation moves its rows.
  - A formula decision goes to re-confirm under each of the 4 checks, and holds
    when none fails.
  - An old-rule formula decision holds through a changed cell count, and goes to
    re-confirm on a changed SQL fingerprint.
  - `decide` re-approves a cause decision and a formula decision under their own
    ids, and gives a re-approval as `domain_owner` the entry's new id.
  - `record-answers` writes `answer:` on a formula decision. `decide` writes it
    for an entry that relays the owner's call and drops it for one that does
    not.
  - `sort` lists a cause decision no row carries under "No longer needed", and
    lists nothing for a narrowed sort or a cause on a `closed` group.
  - `sort` prints a count line only when a count moved.
- A new test loads every `src/cube/validation/*.yml` in the checkout, so CI
  catches a tool change that breaks a committed file. Today that is the DDI
  file.
- The 2 Literacy files on their test branch load on this branch, checked once by
  hand.
- Done when a re-run of the DDI validation file, unchanged, leaves every cause
  and formula decision standing. A second check uses the cached DDI run: the
  decisions at `ca637eda4b^` (before the re-decide), re-applied to a run after
  the `scope` edit, keep the cause decisions whose explanations still explain
  their rows.

## Left to the builder

- Where the measure fingerprint sits in the saved result, and whether adding it
  changes `checkpoint_fingerprint` (it should not send every comparison back to
  "never compared").
- The exact wording and order of the count lines.
- The name and shape of the `sort.json` key that holds a formula item's cell
  counts per kind.
- Whether the "no rows carry this cause" line belongs in `sort`'s output, the
  result, or both.
- How `decide` finds the formula decision to re-approve: by the comparison, as
  it finds a cause decision by its cause, or by the approved entry naming the
  existing id, as a comparison decision does.

## Calls made without asking

- New cause decisions record `explanation` only.
- `definitions` is recorded only when the comparison has them at decide time. A
  decision made without them is never checked on them.
- Kinds are a plain set. A decision made on `not_all_rows_matched` cells alone
  re-opens when an `all_rows_matched` cell appears, and the reverse.
- The 2 kinds are named `all_rows_matched` and `not_all_rows_matched`. The new
  lines `sort` prints (the per-kind cell counts, a re-confirm reason) use those
  words. The 2 labels `sort` prints today stay as they are: they are also the
  formula item's cause label, which the owner's session and committed review
  files quote.
- An old-rule formula decision keeps its SQL tie until it is decided again.
- A decision re-approved as `domain_owner` takes a new id, whether or not it has
  an `answer:`. An old-rule formula decision the owner answered has no marker,
  so the marker cannot decide this.
- A re-approval drops `answer:` unless its entry relays the owner's call.
- The key an approved entry uses to relay the owner's call is the builder's to
  name.
- `sort` lists cause decisions whose cause no row carries, under the 2
  conditions above.
- The previous counts are read from the `sort.json` a sort replaces.

## Revision 2026-12-10: comparisons that are off

Added after the live DDI run, on the user's approval. It changes no rule above.

The run listed 7 decisions to re-confirm. 5 of them sit on comparisons with
`confirmed: false`: 3 on sheets the owner retired, 2 on a measure BigQuery
cannot plan (#6705). No `compare` can run those comparisons, so
`its comparison is not in the run; compare it` is false for them and never
clears. Why each comparison is off was recorded only in a YAML comment, which no
result shows.

- A comparison with `confirmed: false` may carry
  `off: {reason: <text>, task: <link or #issue>}`. `reason` is required inside
  it. No `task` means off on purpose, with nothing owed. A `task` means the
  comparison waits on that fix.
- A decision that names an off comparison is kept as it is. It is not applied
  and is not listed to re-confirm. It is listed with its comparison and comes
  back into play when the comparison is turned on.
- Every result lists the off comparisons in 3 groups: off on purpose; off,
  waiting on a fix; off, no reason recorded. `compare` says the same on each
  comparison it skips for being off. `ask-owner` lists the first 2 groups under
  "Notes" and names the third on stderr.
- A comparison that is off with no `off:` still loads. Files written before the
  key exist, and a draft comparison is off until the analyst confirms it. The
  tool prompts for a reason; it does not refuse.
- The tool files no issue. The skill tells Claude to draft one for a comparison
  that waits on a fix, for the analyst to approve. The issue's body says which
  comparison to turn back on when it closes.
- Verdicts do not change: an off comparison says nothing about its members.

## Revision 2026-12-10: where the measure's formula is read

Review of the build found that the measure-only compiled query does not always
hold the measure's formula, so the `measure` key now comes from the comparison's
own cell query.

- Cube answers a measure-only query from a rollup when one carries the measure.
  That SQL sums the rollup's stored columns, so it does not change when a
  measure the formula is built from changes. A live check on `pct_taken`
  confirmed it.
- Cube Cloud and a `--local-main` server quote the rollup form differently, so
  one decision read as changed between the two.
- `pipeline.measure_fingerprint` now takes the measure's SELECT item from the
  cell query `compare` already compiles. That query is refused when a rollup
  answers it, so it always reads the fact. A `scope` or dim edit still leaves
  the item alone.
- A query Cube compiles in stages selects the measure as a column of its last
  stage. There the fingerprint covers everything ahead of the outer FROM, so a
  formula decision on such a measure also re-opens when its dims or filters
  change.
- A result saved before this revision holds a fingerprint of the old form.
  Compare the comparison again before deciding its formula item, or the decision
  reads "Cube's formula for the measure changed" on the next compare.
