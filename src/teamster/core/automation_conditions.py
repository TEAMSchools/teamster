from dagster import AssetSelection, AutomationCondition

_MAX_VIEW_DEPTH = 10
_VIEW_SELECTION = AssetSelection.tag("dagster/materialized", "view")

_EXTERNAL_SOURCE_SELECTION = AssetSelection.all(
    include_sources=True
) - AssetSelection.all(include_sources=False)

_SINCE_LAST_HANDLED = (
    AutomationCondition.newly_requested() | AutomationCondition.newly_updated()
)


def _build_dbt_condition(
    *extra_triggers: AutomationCondition,
    requested_reset_triggers: AutomationCondition | None = None,
    allow_missing_deps: bool = False,
) -> AutomationCondition:
    """Build a dbt automation condition with the shared structure.

    All four dbt conditions (view, union_relations, table, cron) share the
    same skeleton — they differ only in what additional triggers (beyond
    newly_missing) cause a materialization request.

    The shared structure is a fork of AutomationCondition.eager() with:
    - code_version_changed on its own .since(newly_updated) so it only resets
      after successful materialization, not on request
    - any_deps_missing ignoring external source assets
    - initial_evaluation omitted from .since() reset to avoid suppressing
      newly_missing permanently

    There is no dep-code-version gate. A previous version of this builder
    blocked materialization when a direct dep had
    ``code_version_changed().since(newly_updated())``; that operator is
    cursor-based (compares to the evaluator's prior tick, not the dep's
    stored materialization), so the SINCE memory could capture phantom
    "true" state from any past tick — sensor restart, condition tree
    change, manifest re-parse — and never reset when the dep was already
    in sync (no ``newly_updated`` event to clear it). The gate produced
    permanent deadlocks on FRESH deps while the in-CL race it nominally
    prevented was already covered by dbt's intra-build DAG ordering plus
    ``any_deps_missing`` / ``any_deps_in_progress``.

    ``requested_reset_triggers`` stay armed until this asset is requested,
    not until it is updated. A materialization from a run that started
    before the trigger fired (a stale in-flight run, or a manual UI run)
    therefore cannot consume it. Stock eager() resets on newly_updated, so
    an upstream update that lands during the asset's own run is cleared by
    that run's completion and never re-runs.

    Known limits of the requested reset:
    - A trigger that fires on the tick right after the request is dropped:
      that tick's newly_requested reset wins, because the trigger carries no
      timing metadata. The requested run usually has not started yet, so it
      reads the new data.
    - A manual materialization does not clear a pending trigger, so one
      extra run follows it.

    ``allow_missing_deps`` drops the ``any_deps_missing`` guard. An
    unpartitioned model over a daily-partitioned dep otherwise freezes for
    good on one never-materialized partition. Use it only where a gap costs
    no records for good: each dep partition is a full snapshot, so a gap
    loses a day; or each holds its own rows and the model rebuilds when a
    late partition lands, so a gap delays those rows.
    """
    triggers: AutomationCondition = AutomationCondition.newly_missing()
    for trigger in extra_triggers:
        triggers = triggers | trigger

    handled = triggers.since(
        _SINCE_LAST_HANDLED
    ) | AutomationCondition.code_version_changed().since(
        AutomationCondition.newly_updated()
    )
    if requested_reset_triggers is not None:
        handled = handled | requested_reset_triggers.since(
            AutomationCondition.newly_requested()
        )

    condition = AutomationCondition.in_latest_time_window() & handled
    if not allow_missing_deps:
        condition = condition & ~AutomationCondition.any_deps_missing().ignore(
            _EXTERNAL_SOURCE_SELECTION
        )

    return (
        condition
        & ~AutomationCondition.any_deps_in_progress()
        & ~AutomationCondition.in_progress()
    )


def _build_any_ancestor_updated(
    max_depth: int = _MAX_VIEW_DEPTH, view_selection: AssetSelection | None = None
) -> AutomationCondition:
    """Detect updates in ancestor assets, including through intermediate views.

    Covers all depths:
    - Direct deps: any_deps_updated() detects when a direct dep is updated
    - Ancestors through views: recursive any_deps_match (up to max_depth
      levels) detects when a grandparent+ asset is updated through a chain
      of intermediate views that weren't re-materialized

    For a chain like Table_A -> View_1 -> ... -> View_N -> Table_B,
    this condition on Table_B detects when Table_A is updated.

    If view_selection is provided, recursion only follows deps matching that
    selection (i.e., views), stopping at the nearest table boundary. This
    avoids exponential blowup when evaluating wide DAGs.
    """
    condition = AutomationCondition.any_deps_updated()

    for _ in range(max_depth - 1):
        recurse = AutomationCondition.any_deps_match(condition)

        if view_selection is not None:
            recurse = recurse.allow(view_selection)

        condition = AutomationCondition.any_deps_updated() | recurse

    return AutomationCondition.any_deps_updated() | AutomationCondition.any_deps_match(
        condition
    )


def _build_any_ancestor_code_version_changed(
    max_depth: int = _MAX_VIEW_DEPTH,
) -> AutomationCondition:
    """Detect code version changes in ancestor assets.

    For a chain like Table_A -> View_1 -> ... -> View_N -> union_view, this
    detects when Table_A's raw SQL changes (e.g., a column is added to a
    staging model), even through intermediate views.

    Unlike _build_any_ancestor_updated, this does NOT restrict recursion with
    view_selection. code_version_changed() is self-referential (checks the
    asset's own code version), not dep-relative like any_deps_updated().
    Restricting to view deps would filter out the table whose code version
    actually changed.
    """
    condition = AutomationCondition.code_version_changed()

    for _ in range(max_depth - 1):
        condition = (
            AutomationCondition.code_version_changed()
            | AutomationCondition.any_deps_match(condition)
        )

    return AutomationCondition.any_deps_match(condition)


def _build_parent_code_change_landed(
    max_depth: int = _MAX_VIEW_DEPTH, view_selection: AssetSelection | None = None
) -> AutomationCondition:
    """Detect the tick a parent's post-code-change materialization lands.

    For each parent X, ``pending`` is true from the tick X or any of its
    ancestors changes code version until X next materializes. ``landed`` is
    true on the tick ``pending`` turns off, i.e. the tick X's rebuild lands.

    code_version_changed() alone cannot express this: it is true for exactly
    one tick (it compares against the previous tick's cursor), which is the
    deploy tick, before X has rebuilt.

    ``newly_true()`` is evaluated first so its child always sees the full
    subset. The ``newly_updated()`` conjunct keeps a cursor-less first
    evaluation (after a condition tree change) from firing for parents that
    did not update.

    Recursion follows view parents only (view_selection), so a table behind a
    view counts as a parent, mirroring _build_any_ancestor_updated.
    """
    pending = (
        AutomationCondition.code_version_changed()
        | _build_any_ancestor_code_version_changed(max_depth - 1)
    ).since(AutomationCondition.newly_updated())

    landed = (~pending).newly_true() & AutomationCondition.newly_updated()

    condition = AutomationCondition.any_deps_match(landed)

    for _ in range(max_depth - 1):
        recurse = AutomationCondition.any_deps_match(condition)

        if view_selection is not None:
            recurse = recurse.allow(view_selection)

        condition = AutomationCondition.any_deps_match(landed) | recurse

    return condition


def dbt_view_automation_condition() -> AutomationCondition:
    """Automation condition for dbt VIEW models.

    Views are computed on read and don't store physical data. Only re-runs
    when the view's own definition changes — NOT on upstream data changes.

    Triggers: newly_missing, code_version_changed.
    """
    return _build_dbt_condition()


def dbt_union_relations_automation_condition() -> AutomationCondition:
    """Automation condition for dbt views using the union_relations macro.

    These views have compiled SQL that resolves column lists at run time.
    Because code_version is a SHA1 of raw_code (the Jinja source), not
    compiled SQL, the view's own code_version_changed won't fire when the
    macro output changes due to upstream schema changes.

    Behaves like a view, plus one trigger: rebuild on the tick a parent's
    post-code-change materialization lands (the parent's own code or any
    ancestor's), looking through view parents to the table behind them. It
    does NOT fire on the deploy tick, when the parent still has its old
    schema (issue #4290), and it does NOT fire on upstream data-only updates.

    Known limits:
    - A parent that reloads and finishes its rebuild within one sensor tick is
      missed: pending arms and resets on the same tick and the reset wins.
    - If a parent table does a data rebuild before its changed ancestor
      rebuilds, pending clears early and the view rebuilds against the old
      schema; the later rebuild does not re-fire it.
    - A second parent that lands on the tick right after the view was requested
      is dropped: that tick's newly_requested reset wins, because the trigger
      carries no timing metadata. Usually harmless (the requested run compiles
      after the landing), except for a table behind a view parent, which
      ~any_deps_in_progress does not hold back.
    - A phantom pending (stale cursor state) costs at most one extra view
      rebuild. It cannot deadlock: this is a trigger, not a gate.
    """
    return _build_dbt_condition(
        requested_reset_triggers=_build_parent_code_change_landed(
            view_selection=_VIEW_SELECTION
        )
    )


def dbt_table_automation_condition(
    allow_missing_deps: bool = False,
) -> AutomationCondition:
    """Automation condition for dbt TABLE models.

    Tables store physical data and must re-materialize when upstream changes.

    Adds ancestor update detection: recursive any_deps_match (up to
    _MAX_VIEW_DEPTH levels) detects upstream table updates through
    intermediate views that aren't re-materialized.

    Triggers: newly_missing, any_deps_updated (direct + through views),
    code_version_changed. The ancestor-updated trigger resets on request
    only, so an upstream update that lands mid-run triggers one more run.
    any_deps_updated ignores updates from runs that also targeted this
    asset, so a single run that builds the chain does not re-fire it.

    Args:
        allow_missing_deps: Drop the missing-deps guard (see
            ``_build_dbt_condition``).
    """
    return _build_dbt_condition(
        requested_reset_triggers=_build_any_ancestor_updated(
            view_selection=_VIEW_SELECTION
        ),
        allow_missing_deps=allow_missing_deps,
    )


def dbt_cron_automation_condition(
    cron_schedule: str,
    cron_timezone: str | None = None,
    allow_missing_deps: bool = False,
) -> AutomationCondition:
    """Automation condition for expensive dbt TABLE models on a cron cadence.

    For wide/expensive tables whose consumers refresh on a schedule (nightly
    extracts, Cube pre-aggregation refresh keys), the eager table condition
    wastes warehouse spend: every upstream data refresh triggers a full
    rebuild whose freshness nothing consumes. This condition swaps the
    ancestor-updated trigger for a cron tick.

    Deliberately NOT AutomationCondition.on_cron(): its
    all_deps_updated_since_cron gate never fires when any dep on a slower
    cadence (e.g. a weekly model) skips the window. cron_tick_passed is
    unconditional — a rebuild on a tick where nothing upstream changed is
    accepted waste (a single scan) in exchange for a deadlock-free cadence.

    Triggers: newly_missing, cron_tick_passed, code_version_changed (deploys
    still rebuild immediately). Retains the deps-missing/in-progress guards.
    The cron trigger resets on request only, so a tick that passes during the
    table's own run is not cleared by that run's completion.

    A None cron_timezone falls back to Dagster's cron_tick_passed default
    (UTC). The dbt translator passes its code location's LOCAL_TIMEZONE, so
    dbt models get local ticks without hardcoding a zone here.

    ``allow_missing_deps`` drops the missing-deps guard (see
    ``_build_dbt_condition``).
    """
    return _build_dbt_condition(
        requested_reset_triggers=AutomationCondition.cron_tick_passed(
            cron_schedule=cron_schedule,
            cron_timezone=cron_timezone or "UTC",
        ),
        allow_missing_deps=allow_missing_deps,
    )


def with_failed_deps_guard(condition: AutomationCondition) -> AutomationCondition:
    """Hold an asset back while any dep partition's latest attempt failed.

    For a model that must not build over an incomplete upstream pull. An
    unpartitioned asset over a partitioned dep checks every partition of the
    dep, not a recent window, so one old failed partition holds it until that
    partition is rerun. The wrapped condition's triggers stay armed while
    held, so the asset is requested once the failed partition succeeds.

    Args:
        condition: The asset's automation condition, e.g. the dbt table or
            cron condition.

    Returns:
        The condition, false while any dep partition is failed.
    """
    return condition & ~AutomationCondition.any_deps_match(
        AutomationCondition.execution_failed()
    ).with_label("any_deps_failed")
