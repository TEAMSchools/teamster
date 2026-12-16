# Cube validation: one `validate` command and a thinner skill: design

Issue: #6716, proposals 3 and 4. Proposals 1 and 2 shipped in PR #6741. This PR
may close the issue.

The rule ledger for proposal 4 is a file of its own:
[2026-12-10-cube-validation-validate-command-rule-ledger.md](2026-12-10-cube-validation-validate-command-rule-ledger.md).

## Intent

Two things still slow a validation down after #6741.

- The analyst has to remember the order of the commands and which flags must
  match: `sort` after every `compare`, `--local-main` on both or neither, the
  same `--fact-dataset` on every command of one check, a full `sort` before
  reading a formula decision's state.
- `.claude/skills/cube-validation/SKILL.md` is 1,029 lines. It mixes what to do
  with why, and with descriptions of what each command prints. Claude loads all
  of it for every step, and the analyst cannot find the next action in it.

A third thing came up while building #6741. When the validator changes how it
reads Cube's formula for a measure, every formula decision goes to re-confirm
the next time its comparison is compared, though no formula changed. Commit
`efb8f18aa3` did that once already.

## Goals

- One command, `validate <file> --local-main`, runs the usual loop: compare,
  record the run against the Cube it used, sort. The order and flag rules above
  hold because the command runs both steps itself.
- A formula decision keeps standing through a change in how the validator reads
  Cube's formula, when Cube's SQL for the comparison is the same as in the saved
  result. No full run and no analyst action.
- `validate --local-main` says whether Cube Cloud serves the model it just
  validated, when Cube Cloud can be reached.
- `SKILL.md` becomes a runbook of about 250 lines: what to run, what to decide,
  what to post.
- Every rule in today's skill has a named landing place. None is lost.
- The skills say where `cube-builder` ends and `cube-validation` begins.

## Non-goals

- Any change to what `compare`, `sort`, `decide` or the other commands do. They
  stay, for narrow uses: `compare --comparison <id>` to force one,
  `sort --trace`, `sort --comparison <id>`. One addition: a full `sort` records
  1 more key in `sort.json` (_When the sort is skipped_).
- Any change to how a decision holds or re-opens (#6741 settled that).
- The other 2 items parked on #6716: `sort.no_row_causes` keyed by comparison
  and cause, and the 3 callers that compile a measure on its own
  (`find_field.py`, `results.py`, `builder.py`). The design needs neither.
- Any change to `scripts/cube_validation/verdicts.py` or to the
  `cube-validation-answers` skill. `validate` calls the verdict functions that
  `compare` and `sort` call today.
- Any edit to `src/cube/validation/ddi_suite.yml`, its explanations, reviews or
  verdicts. DDI is parked on #6415.
- Holding verdicts on what Cube Cloud serves. Verdicts vouch for the model on
  `main`, as #6704 built them, and the deployed check only reports.

## Anti-goals

- A `validate` that fails, or writes no verdicts, because Cube Cloud is down.
  The local path exists for that outage.
- A real change to Cube's formula that hides behind a fresh fingerprint.
- A second re-confirm rule. A decision that cannot be re-keyed reads re-confirm
  and is approved again through `decide`, like any other.
- A `validate` that hides which step refused, or what each step spent.
- A runbook so short that Claude makes a wrong move the tool does not refuse.
- A guide that fills with descriptions of what the tool prints. Those belong
  beside the code that prints them.

## Constraints

- The #6704 provenance checks stay as they are: `verdicts.not_production`,
  `sorted_elsewhere`, `formula_checked_elsewhere`.
- Every decision in `src/cube/validation/*.yml` keeps loading. The test from
  #6741 that loads every committed file covers this.
- `docs/guides/cube-validation.md` is published (it is in the `mkdocs.yml` nav),
  so `mkdocs build` must pass.
- Comments and docstrings follow `.claude/rules/comments.md`: the constraint and
  the why a future editor needs, no measurements, no history.
- Edits to skills and guides follow `.claude/rules/claude-md-editing.md`: before
  changing a rule, search for its restatements and update or replace each.
- Validation-file changes go in their own commits, apart from tool changes.

## How it works today

- `compare` compiles today's SQL for every confirmed comparison that has a
  result. A comparison is current when its entry, its rebuild check and both
  sides' SQL fingerprints equal the result's (`results.stale_comparisons`). A
  plain `compare` compares only the comparisons that are not current.
- When nothing needs comparing but the last `run.json` was checked against
  another Cube, `compare` composes `run.json` again to record this one. This is
  the "re-record" in the issue's wording.
- `compare` saves each comparison's measure fingerprint in its result
  (`pipeline.measure_fingerprint`): a hash of the measure's own SELECT item in
  the compiled cell query. A formula decision records it as
  `fingerprints.measure` and holds while the 2 are equal.
- `sort` refuses to sort a run of one Cube on another, and the verdict writers
  refuse a sort that ran elsewhere. Both checks are in `cli.py` and
  `verdicts.py`.
- `sort.checked_sort` is the gate `decide`, `ask-owner` and the verdict writers
  use: it refuses a saved sort that no longer fits the run or the decisions. It
  does not refuse after `explain` saves a new explanation: `explain` rewrites
  the sort's items only, and the closed groups stay as the last `sort` left
  them. That is why the skill says to `sort` after `explain` and before
  `decide`.
- `sort`, and every command that reads the saved run, refuse when the file's
  decisions changed since the run was composed, and say to `reapply`.

## Approaches

### `validate`

- **A. A thin conductor. Chosen.** A new module, `validate.py`, opens 1 Cube
  session and runs the plain `compare`, the re-key and a full `sort` through the
  functions the 2 commands call today. `compare` and `sort` keep their code and
  their tests.
- **B. A plus a closing `Next:` line** that says what waits (items to decide,
  decisions to re-confirm). It would let the skill drop more prose, at the cost
  of an output that must stay right as the piles change.
- **C. Fold the sort into `compare`.** No new command name, but every caller of
  `compare` pays for a sort, `cube-builder`'s build check included, and it is
  not how the issue words proposal 3.

The analyst picked A.

### The re-key

- **1. Rewrite the decision. Chosen.** `validate` updates the saved result and
  each formula decision whose `fingerprints.measure` matched the old value. The
  analyst commits the diff.
- **2. Refresh the saved result only.** The decision reads re-confirm and the
  analyst approves it again through `decide`. Nothing committed changes on its
  own, but the analyst re-confirms a decision where nothing changed.

The analyst picked 1. It narrows an anti-goal of the #6741 design ("a validator
that rewrites committed decisions on its own"): `validate` may rewrite 1 key,
`fingerprints.measure`, under the proof below, and nothing else.

### The deployed check

Added during the design, on the analyst's question whether the validator always
checks that Cube is up to date.

- **1. Report only. Chosen.** A mismatch is printed and kept beside the run.
  Verdicts are written as today.
- **2. Hold verdicts** while Cube Cloud serves different SQL. It needs a change
  in `verdicts.py` and a rule for when Cube Cloud cannot be reached; if that
  also held verdicts, the local path would stop working during an outage.

The analyst picked 1.

### The skill

One way fits, because the issue sets where the text goes: the runbook keeps what
Claude must do, the guide takes the why, and the code takes what the tool does.
A skill that keeps reference files in its own folder was not considered further:
it would hold a second copy of what the guide and the docstrings say.

## Design: `validate`

### The command

```text
validate <file> [--local-main] [--email <email>]
         [--fact-dataset <dataset> [--keep-also-fact <table>]...]
         [--moment <ISO time>] [--resume | --restart]
         [--comparison <id>]... | [--all]
         [--max-usd <n>] [--max-usd-per-day <n>]
```

Every flag means what it means on `compare`. `--comparison` and `--all` pick
what is compared, never what is sorted. `validate` takes no `--trace`,
`--no-explanations` or sort-narrowing flag: for those, run `sort`.

Without `--local-main` it uses the Cube that `CUBE_REST_URL` names, as `compare`
and `sort` do.

It runs these steps in 1 Cube session, so with `--local-main` the local server
starts once and serves all of them:

1. **Re-key** (below). Production runs only.
2. **Compare**, exactly as `compare` with the same flags: the checks before any
   query, the price, the comparisons, and `run.json` composed against this
   session's Cube.
3. **Re-key again.** The compare can bring back a result that an unfinished run
   saved under the old reading, so the same rule runs once more. It seldom finds
   anything.
4. **Apply the decisions**, as `reapply` does, when the file's decisions differ
   from the ones the run was composed with: after a hand edit, a `decide`, or a
   re-key.
5. **Sort**, always full: every comparison, explanations on, no trace. Skipped
   when the saved sort still fits (below).
6. **Verdicts**, through the calls `compare`, `sort` and `reapply` make today.
7. **Deployed check** (below): does Cube Cloud serve this model? It reports and
   changes nothing.

- A refusal at any step ends the command with exit 1 and names the step. What
  earlier steps finished is kept, as when `compare` succeeds today and a later
  `sort` refuses.
- "Every comparison's latest result is current" is not a refusal. The command
  goes on.
- A refusal while applying the decisions (2 decisions that claim 1 item, say)
  ends the command at step 4, as `reapply` refuses today.
- Each step prints its own price line, as today. `--max-usd` caps each step on
  its own, and the daily cap is shared.
- The command prints a heading before each step that prints anything, so the
  output reads in parts.

### The order rules it takes over

| Rule the analyst holds today                              | How `validate` holds it              |
| --------------------------------------------------------- | ------------------------------------ |
| Run `sort` after every `compare`                          | It runs both                         |
| Sort on the Cube `compare` used (`--local-main` on both)  | 1 Cube session serves both           |
| Give every command of one check the same `--fact-dataset` | 1 set of flags                       |
| Read a formula decision's state only after a full `sort`  | Its sort is always full              |
| After `main`'s `src/cube` changes, `compare` to record it | Step 2 does, with nothing to compare |
| Run `reapply` after a hand edit to `decisions:`           | Step 4 applies them                  |

The rules stay true for anyone who runs `compare` and `sort` by hand, and the
tool keeps refusing where it refuses today.

### The re-key

One rule. For each confirmed comparison that has a saved result:

- The comparison is **current**: `results.stale_comparisons` does not name it.
  Its entry, its rebuild check and both sides' SQL are what the result was
  compared on.
- `validate` reads the measure fingerprint from today's compiled cell query.
- When the comparison is current and that fingerprint differs from the saved
  one, the validator's reading changed. The SQL is the same, and the fingerprint
  depends on nothing but the SQL and the reading. `validate` then:
  - rewrites `fingerprints.measure` on each formula decision of that comparison
    whose value equals the saved fingerprint;
  - writes today's fingerprint into the saved result, and composes `run.json`
    again so the offline commands read it;
  - prints the comparison and the ids of the decisions it rewrote, and ends with
    a line saying to commit the validation file as a validation-file change.
- A saved result that holds no measure fingerprint gets today's the same way. It
  was saved before the key existed, and no decision can match it.

Why the proof holds for every comparison: the result's `cube` fingerprint
(`pipeline.expanded_fingerprints`) hashes the expansion of the compiled cell
query with no cut, and `pipeline.measure_fingerprint` reads the measure's item
from that same compiled query. A comparison with cuts or a staged (`WITH`) query
is covered the same way. A test pins the 2 functions to 1 query, so a later edit
to either cannot break the proof unseen.

What it never does:

- It never re-keys a comparison that is not current. Step 2 compares that
  comparison in the same run. Its formula decision then reads re-confirm, and
  the analyst approves it again through `decide`. When `--comparison` left it
  out of step 2, the sort's existing line names it: "compare it, then sort".
- It never touches a decision whose `fingerprints.measure` differs from the
  saved fingerprint. That decision already read re-confirm.
- It never touches a cause decision, a formula decision written before `kinds`
  (it has no `measure`), or a decision on a comparison that is off.
- It changes no key but `measure`. `answer:`, the call, the reason and the task
  stay as they are.
- It does nothing on a run that is not production's, as
  `verdicts.from_production` reads it. Decisions belong to production, so a dev
  build's run re-keys nothing, and 1 line says so. `--fact-dataset` naming the
  file's own dataset is a production run.

Order of the writes: the validation file first, all of its decisions or none,
then the saved results. If the second write fails, the next `validate` finds the
decision already on today's fingerprint and only refreshes the result.

Two limits, stated in the guide:

- A re-key carries a decision forward on the old reading's word. Whatever the
  old reading could not see, it still has not seen.
- Once the SQL has also changed, the validator cannot tell a changed reading
  from a changed formula. The decision reads "Cube's formula for the measure
  changed", and the analyst checks and approves again.

### When the sort is skipped

A full sort reads 4 things: the run's results, the stored explanations, the Cube
it asks, and the validator's own check versions. `sort` records a digest of them
in `sort.json` under a new key, written only by a full sort (no `--comparison`,
explanations on; `--trace` still counts as full).

`validate` skips step 5 only when all of these are true:

- the saved `sort.json` has the key, and it equals the digest of today's inputs;
- the saved sort passes `sort.checked_sort` for the run.

It then prints that nothing was sorted and that `sort` forces one. Otherwise it
sorts.

- After `explain` saves or edits an explanation, the digest differs, so
  `validate` sorts. This is the case `checked_sort` alone would miss.
- A decision change alone does not force a sort. Step 4 applies it, as `decide`
  and `reapply` do today.
- A re-key alone does not force a sort either: it changes no input of the sort.
  A re-key with nothing to compare costs Cube compiles and no BigQuery query,
  which is what the parked item on #6716 asks for.
- A `sort.json` written before the key existed has none, so the first `validate`
  of an existing run sorts once.

### The deployed check

A `--local-main` run proves the model on `main` matches the dashboard. It does
not prove Cube Cloud serves that model: a deploy can fail or lag. The guide says
so today ("Not checked: that Cube Cloud deployed the validated commit").

The check runs as the last step when all of these are true:

- the run used `--local-main` and is production's (`verdicts.from_production`);
- `CUBE_REST_URL` and `CUBE_API_SECRET` are set, and the URL's host is
  production Cube's (`verdicts.PRODUCTION_CUBE_HOST`, read, not changed).

What it does, for each confirmed comparison whose result is current:

- It asks Cube Cloud to compile the comparison's queries, with the same email,
  and compares the SQL with what the local server compiled in this session.
- It prints 1 summary line, naming the host: how many comparisons Cube Cloud
  compiles the same.
- It lists each comparison Cube Cloud compiles differently, and each it cannot
  compile, with Cube Cloud's reason (a member not deployed yet, say).
- It writes the outcome to a small file beside `run.json`: the host, the tree it
  was checked against, and the comparison ids under `same`, `differs` and
  `cannot_compile`. Ids and fixed words only. Nothing reads the file yet.

What it never does:

- It never changes verdicts, the exit code, or any committed file.
- It never bills: compiles only.
- It never fails the command. When Cube Cloud cannot be reached, or the
  variables are unset, it prints "Cube Cloud not checked" with the reason.
- It does not run on a dev build, whose model is not deployed, nor on a run
  without `--local-main`: that run asked Cube Cloud itself, and 1 line says that
  `main` was not checked.

One assumption has to be tested before this step is built: that Cube Cloud and
the local server compile the same SQL for the same model. `compare` already
relies on it when a run moves between the 2. The plan's first task for this step
tests it live on 1 comparison, compiles only, on the analyst's go.

- If the 2 differ for a reason that is not the model (quoting, a setting), the
  builder stops and brings it to the analyst before building further.
- If Cube Cloud's API is still on hold, the step is built against fakes, prints
  "not checked" in live use, and the live test waits for access.

In the runner, a `--local-main` run sets `CUBE_REST_URL` again to get the check.
The runbook's runner recipe says so.

### Where the code goes

- `scripts/cube_validation/validate.py`: the conductor, the re-key and the
  deployed check. Each rule above is a function there, tested there.
- `cli.py`: the `validate` parser and its dispatch. The bodies of the `compare`
  and `sort` branches of `_dispatch` move into functions that take an open Cube
  session, so `validate` and the 2 commands share them.
- `latest.py`: a writer for a result's measure fingerprint, beside
  `add_formula_check`.
- `sort.py`: the digest of a full sort's inputs, and its key in `sort.json`.
- `config.py`: nothing new if `write_decision` serves; the builder decides
  (_Left to the builder_).

## Design: the skill

### What stays in `SKILL.md`

A line stays only when Claude would do the wrong thing without it and the tool
would not stop it:

- what to run, decide, show the analyst, wait for, or post, and in what order;
- a privacy or posting rule, or anything the tool cannot check, such as a
  person's name in a decision's reason;
- a judgment the tool cannot make: which call fits, when to stop and ask, "never
  loosen `decimals`", anything that is the analyst's call;
- a wrong move that fails silently.

Everything else leaves:

- **Why** a rule exists goes to `docs/guides/cube-validation.md`.
- **What a command does**, prints, skips, keeps or refuses goes to that
  command's docstring. Most of it is there already; the skill's copy is deleted.
- **A validation-file key** is documented at its field in `config.py`.
- **An instruction the tool prints** at the moment it applies (a refusal that
  names the next step) is deleted from the skill. The runbook keeps the line it
  has today: a refusal is an answer, fix its cause.

When Claude must know something before acting, and it lives in code or the
guide, the runbook keeps 1 pointer line: "Read `<file>` `<symbol>` before
`<step>`". Two cases need it for certain: the optional comparison keys before
writing a comparison, and the contract an explanation query must meet before
writing one.

### The runbook's shape

About 250 lines, in this order:

1. Who owns what (below)
2. Rules: the posting and privacy rules, unchanged in meaning
3. Running a command: the runner, `--local-main`, exit codes, `--fact-dataset`
4. The steps, each a few lines:
   1. List the measures
   2. Find the field and read the sheet
   3. Write the comparison
   4. Rebuild the sheet
   5. Validate: `validate <file> --local-main`
   6. Explain causes
   7. Decide
   8. Ask the owner
   9. Record the answers
   10. Describe
5. Renaming a validation file
6. Reporting a result

Step 5 replaces today's steps 5 and 6 where they tell the analyst to run
`compare` and then `sort`. The skill's front matter keeps its triggers.

### The ledger

The ledger lists every rule in the skill at `23c0fa7371`, by line, with where it
lands: the runbook section, a guide section, a docstring or comment, or the tool
message that already says it. For a landing in code or the guide it says whether
the text is there already or has to be written.

What it found, counted by landing (a rule can land in 2 places):

| Landing                           | Count |
| --------------------------------- | ----- |
| Rules in today's skill            | 427   |
| Stay in the runbook               | 176   |
| The tool already says it          | 58    |
| In a docstring or comment already | 280   |
| Docstring or comment to write     | 25    |
| In the guide already              | 119   |
| Guide text to write               | 8     |
| Runbook pointers to a docstring   | 8     |
| Made automatic by `validate`      | 13    |

- Most of what leaves the skill is already written where it lands, so the move
  is mostly deletion. The new text is 25 comments and 8 guide passages.
- The guide gets 3 new headings: "Which moment each side reads", "Explaining a
  cluster" and "Writing a sheet query".
- 176 rules do not fit in 250 lines at 1 line each with the runner recipe and
  the examples. The builder merges rules that say 1 thing about 1 step and keeps
  every rule's meaning; if the runbook still runs long, the meaning wins over
  the line target.
- The plan's doc tasks are built from the ledger: 1 task per landing file.
- A fresh reviewer checks the finished diff against the ledger before the PR
  opens: every "to write" landing exists, and every line that left the skill has
  its landing.
- The ledger also lists 7 places where today's skill or a docstring is wrong or
  stale. A wrong sentence that moves is written correctly where it lands. A
  stale docstring the move does not touch goes on the side-findings comment on
  #6716, not into this PR.

### The hand-off between the 2 skills

From the analyst's comment on #6716:

- Each skill opens with a short "Who owns what": `cube-builder` owns kickoff
  through plan approval, each PR's build check before it merges, the same
  comparison against production after it merges, _Sweep_ and _Close-out_.
  `cube-validation` owns whole-sheet validation by wave: explain, decide, owner
  review. Both point at the table under "2 checks: build check and validation"
  in `docs/guides/cube-dashboard-build.md`.
- `cube-builder` _Plan_ gets a last step: once the plan is approved and the wave
  issues are open, start wave 1 with the `cube-validation` runbook, before any
  build. Today this appears only in _Plan_ step 3 and in _Finish_.
- _Close-out_ step 4 keeps its prompt for wave 2.

### Other text that names the loop

These tell the reader to run `compare` and then `sort`, and change to
`validate`: `docs/guides/cube-validation.md` ("The steps", "Running without Cube
Cloud"), `docs/guides/cube-dashboard-build.md` (step 7 of the overview table, "2
checks", the wave steps), the `cube_validation/` row of `scripts/CLAUDE.md`,
`cube-builder` where it runs the production check, and the module docstring of
`cli.py`. The builder searches `.claude/`, `docs/guides/` and every `CLAUDE.md`
for other copies before editing.

## Testing and done

- Suite: `uv run --with duckdb pytest tests/scripts/cube_validation -q`.
- One test per rule, written against the function that holds it, in
  `tests/scripts/cube_validation/test_validate.py`. No copy of a rule's test at
  the `cli` level.
- The rules to test:
  - A current comparison whose fingerprint differs is re-keyed: the result and
    each matching formula decision take today's fingerprint, and nothing else in
    the decision changes.
  - A comparison that is not current is not re-keyed.
  - A decision whose `measure` differs from the saved fingerprint is left alone.
  - A result with no measure fingerprint gets one.
  - A dev build re-keys nothing.
  - A failed result write after the file write is repaired by the next run.
  - `expanded_fingerprints` and `measure_fingerprint` read the same compiled
    query.
  - A result the compare took from an unfinished run's checkpoint is re-keyed by
    the second pass.
  - A changed `decisions:` block is applied before the sort.
  - The sort runs after a compare that compared something, on the same Cube.
  - The sort is skipped when the saved sort's inputs digest equals today's.
  - The sort runs when an explanation changed since the saved sort, when the
    saved sort was narrowed, and when it ran on another Cube.
  - A narrowed sort writes no inputs digest.
  - A refusal in the compare step stops the command before the sort.
  - The deployed check lists a comparison Cube Cloud compiles differently, and
    one it cannot compile, and verdicts are written all the same.
  - The deployed check prints "not checked" when Cube Cloud cannot be reached,
    when the variables are unset, and when the host is not production's.
  - The deployed check leaves out a comparison that is not current, and does not
    run on a dev build or without `--local-main`.
- `cli.py` gets 1 test that `validate` reaches the conductor with its flags.
- The test that loads every committed validation file still passes.
- `mkdocs build` passes, and `trunk check` is clean on every changed file.
- Doc check: the ledger reviewer's pass (above).
- Live test of the deployed check's assumption (above), compiles only, on the
  analyst's go.
- Live check: 1 `validate --local-main` run, on the analyst's go at the time and
  on a file the analyst names. DDI is parked, and it is the only validation file
  on `main`.

## Left to the builder

- Whether `compare.compare` takes the staleness result from `validate` or
  computes it again. The re-key must not make a second Cube compile necessary
  where 1 can be shared, but correctness comes first.
- How `run.json` is composed again after a re-key. `results.composed_from` does
  not look at measure fingerprints, so the existing "compose again" branches do
  not fire on their own.
- Whether the decision rewrite uses `config.write_decision` or a narrower line
  edit. `write_decision` replaces the whole item, which drops a comment inside
  it.
- The name of the `sort.json` key, and exactly what the digest hashes, within
  the 4 inputs named above.
- The wording of the step headings and of the re-key lines.
- Whether the deployed check compares the compiled SQL as Cube returns it or
  after expansion, and which of a comparison's queries it compiles, as long as a
  model change that would make the comparison stale also shows as a difference.
- The name of the deployed check's file.

## Calls made without asking

- `validate` works without `--local-main` too.
- `--max-usd` caps each step on its own.
- `validate` always sorts in full, and has no trace.
- The sort is skipped when the saved one still fits, judged by a digest of its
  inputs that a full `sort` records. This adds 1 key to `sort.json`.
- The re-key runs before the compare and again after it.
- `validate` applies changed decisions itself, where `sort` alone would refuse
  and say to `reapply`.
- A result with no measure fingerprint is given one.
- A run that is not production's re-keys nothing.
- No version number marks the reading. A differing fingerprint on unchanged SQL
  is the signal.
- The deployed check runs only against production Cube's host, never fails the
  command, and exits 0 on a mismatch.
- The deployed check's outcome is kept in a file of its own, so no saved format
  an existing command reads has to change.
- The runbook is about 250 lines. The number is a target, not a test.
- The ledger is a file beside this spec, since it is longer than the spec.
- The hand-off comment on #6716 is part of proposal 4.
- What the ledger finds wrong in today's skill goes to the side-findings comment
  on #6716.
