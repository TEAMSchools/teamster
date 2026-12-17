# Bound the dates input of the staff work history join

Refs #6898.

## Why

Every Cube query on staff work history costs about 140 slot-minutes, whatever
its date range, and multi-year queries can fail with `billingTierLimitExceeded`.
Cube emits every join as a `LEFT JOIN`. For this `BETWEEN` range join, BigQuery
does not push the ON-clause date bound into `dim_dates`, so it compares each of
the ~31.6k work history periods with all ~2.9M dates (2000 to 9999).

Measured on the compiled Cube query (3 academic years, title filter, grouped by
year and title):

| Dates input                           | Slot-ms |
| ------------------------------------- | ------- |
| `dim_dates` as today (1 or 3 years)   | ~8.5M   |
| bounded to today + 2 years            | 122.7k  |
| bounded to 2021-01-01 → today+2 years | 18.6k   |

All shapes return the same rows.

## Goals

- A staff work history query costs about the same for 1 year and for 3, and well
  under the billing tier.
- Every `staff_directory` and `staff_pii` member keeps its name (`dates_*`
  included), so saved queries and workbooks keep working.
- Results do not change.

## Non-goals and anti-goals

- No change to `dim_dates` or any other mart. A shared cap breaks the 9999-12-31
  end-date keys in `fct_work_assignment_compensation` and
  `fct_work_assignment_additional_earnings`.
- No new dbt mart: a bounded copy of `dim_dates` would be a second model at date
  grain (A4).
- No pre-aggregation and no staff-by-day snapshot table.

## Approaches

- A, picked. Bound the dates input for this join only, inside Cube.
- B. Cap the shared `dim_dates`. Rejected: breaks the sentinel keys above, and a
  2100 cap only gets ~46x.
- C. Staff-by-day snapshot fact in dbt. Rejected: a large new table for a gain A
  gets without one.

## Design

1. New private cube `staff_work_history_dates` in `cubes/staff/`, with
   `extends: dates` and a `sql:` that selects, by explicit column list, the
   `dim_dates` columns the `dates` dimensions read, where `date_key` is between
   `2021-01-01` and `CURRENT_DATE('America/New_York') + 2 years`. It reads 1
   model with no join, subquery, CTE, or star. `dates` has no joins, so
   `extends` inherits none.
2. In `staff_work_history`, the `dates` join becomes
   `name: staff_work_history_dates` with `alias: dates`, so the join path and
   the views' `dates_*` names stay. The ON clause keeps only the `BETWEEN`; the
   2-year bound moves into the new cube.
3. A dbt test on `dim_staff_work_history.effective_start_date >= 2021-01-01`, so
   a future load of older ADP history fails the build instead of dropping rows
   from Cube. Its description points at the Cube floor.
4. Rewrite the join comment: the current one says BigQuery filters `dim_dates`
   before the join, which is false.

## Calls left to the builder

- If the join alias named `dates` does not compile, or clashes with the `dates`
  cube, fall back to a plain join to `staff_work_history_dates` with per-member
  `alias:` entries in the 2 staff views to keep the `dates_*` names.
- The floor is a literal. The builder confirms 2021-01-01 is the ADP history
  start in the staging source before relying on it.

## Verification

- Compile the Cube model (`uv run pytest tests/cube/`) and run the dry-run test.
- Through Cube on a branch deployment: the 3-year title query from #6898
  succeeds, matches today's results, and its BigQuery job costs well under 1
  slot-minute. A 1-year query costs about the same.

## Revision 2026-12-17: no floor

Review on #6905 found that nothing in the `dim_staff_work_history` lineage
clamps start dates to 2021-01-01; it is only where ADP job history begins today.
A floor would silently drop any backdated period, and the guard test would turn
a backdated ADP record into a paused staff mart refresh. Charlie chose to drop
the floor: the bounded cube keeps only the 2-year ceiling, selects `*` from
`dim_dates`, and the dbt guard test is removed. Cube also refused the join alias
`dates`, so the staff views alias each member back to its `dates_*` name.
