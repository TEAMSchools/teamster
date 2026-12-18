# cube-match

cube-match shows that Cube matches a Tableau dashboard. Stakeholders trust Cube
only if it matches the dashboards they already use, so each dashboard moved to
Cube is checked this way before it is called validated.

## What "validated" means

A dashboard is validated when both of these hold:

1. **Every formula matched.** For each number on the dashboard, its definition
   (the workbook calculation and the dbt SQL under it) and Cube's measure
   express the same rule, or the difference is recorded.
2. **The data matches.** Every cell of every published sheet matches exactly at
   the decimals the sheet shows, or a recorded rule explains the difference, and
   so does every value of every filter. The numbers Cube serves match its logic.
   A random sample of 60 two-filter combinations shows no unexplained
   difference, which supports: "At 95% confidence, fewer than 5% of two-filter
   combinations of 10 or more students differ."

A published sheet the dashboard file does not list, as a check or as a skip with
its reason, blocks validated: the claim covers every sheet.

## How a check works

- **One query, both sides.** Cube's SQL and the dashboard's SQL run in the same
  BigQuery query. BigQuery reads every table as of the moment a query starts, so
  both sides read the same moment. A table built later on one side than the
  other can still differ; the report shows it as a difference to explain.
- **Every cell, then students.** Every displayed cell is compared. Behind each
  cell that differs, the check lists the students on each side, so a difference
  can be traced to its cause.
- **Rules.** Each judgment call about a difference becomes a rule: a plain
  sentence, the students it covers, and what kind it is (on purpose, a fix owed,
  or a question for the dashboard's domain owner). A cell is explained when
  every student behind its difference is covered by a rule.
- **Fast.** A run aims to finish in 15 minutes per dashboard; one with many
  filter values can take longer. It always ends with a report of what matched,
  what differs, and what was not checked and why.

## Where results go

- Each dashboard's page under
  [Does Cube match the dashboard?](../cube-match/index.md).
- The dashboard's Asana task.
- Cube's own descriptions: when a number differs on purpose, Claude explains it
  to anyone asking about that number in Cube.

## For analysts

Run a check with Claude Code: say "run cube-match on <dashboard>". The
`cube-match` skill walks through setup, the run, and the decisions. Decisions
happen in the conversation; at the end of the session Claude opens one pull
request with them.
