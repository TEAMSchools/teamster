from datetime import UTC, datetime

import pytest
from dagster import (
    AssetKey,
    AssetSpec,
    AutomationCondition,
    DagsterInstance,
    Definitions,
    StaticPartitionsDefinition,
    asset,
    evaluate_automation_conditions,
    materialize,
)

from teamster.core.automation_conditions import (
    dbt_cron_automation_condition,
    dbt_table_automation_condition,
    dbt_union_relations_automation_condition,
    dbt_view_automation_condition,
    with_failed_deps_guard,
)

_VIEW_TAG = {"dagster/materialized": "view"}
_TABLE_TAG = {"dagster/materialized": "table"}


def _get_view_condition() -> AutomationCondition:
    return dbt_view_automation_condition()


def _get_table_condition() -> AutomationCondition:
    return dbt_table_automation_condition()


def test_view_not_requested_on_upstream_update():
    """Views should NOT be requested when an upstream table is updated."""

    @asset(tags=_TABLE_TAG)
    def upstream_table():
        return 1

    @asset(
        deps=[upstream_table],
        automation_condition=_get_view_condition(),
        tags=_VIEW_TAG,
    )
    def my_view():
        return 2

    instance = DagsterInstance.ephemeral()
    all_assets = [upstream_table, my_view]
    defs = Definitions(assets=all_assets)

    materialize(assets=all_assets, instance=instance)

    result = evaluate_automation_conditions(defs=defs, instance=instance)
    assert result.total_requested == 0

    materialize(assets=[upstream_table], instance=instance, selection=[upstream_table])

    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("my_view")) == 0


def test_table_requested_on_upstream_update():
    """Tables SHOULD be requested when a direct upstream table is updated."""

    @asset(tags=_TABLE_TAG)
    def upstream_table():
        return 1

    @asset(
        deps=[upstream_table],
        automation_condition=_get_table_condition(),
        tags=_TABLE_TAG,
    )
    def downstream_table():
        return 2

    instance = DagsterInstance.ephemeral()
    all_assets = [upstream_table, downstream_table]
    defs = Definitions(assets=all_assets)

    materialize(assets=all_assets, instance=instance)
    result = evaluate_automation_conditions(defs=defs, instance=instance)

    materialize(assets=[upstream_table], instance=instance, selection=[upstream_table])

    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("downstream_table")) == 1


def test_table_code_version_change_without_intermediate_materialization():
    """Tables should detect code_version_changed even when the table was
    requested but never actually materialized between version changes.

    Same bug as the view variant: .since(newly_requested) resets the gate
    when the table is requested, and if materialization never happens before
    the next code version change, the event is lost.
    """

    @asset(tags=_TABLE_TAG)
    def upstream_table():
        return 1

    @asset(
        key="my_table",
        deps=[upstream_table],
        automation_condition=_get_table_condition(),
        code_version="1",
        tags=_TABLE_TAG,
    )
    def my_table_v1():
        return 2

    instance = DagsterInstance.ephemeral()
    all_assets = [upstream_table, my_table_v1]
    defs = Definitions(assets=all_assets)

    # Initial materialization
    materialize(assets=all_assets, instance=instance)
    result = evaluate_automation_conditions(defs=defs, instance=instance)
    assert result.get_num_requested(AssetKey("my_table")) == 0

    # Code version changes to "2", table is requested
    @asset(
        key="my_table",
        deps=[upstream_table],
        automation_condition=_get_table_condition(),
        code_version="2",
        tags=_TABLE_TAG,
    )
    def my_table_v2():
        return 2

    defs_v2 = Definitions(assets=[upstream_table, my_table_v2])
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("my_table")) == 1

    # Table is NOT materialized; code version changes to "3"
    @asset(
        key="my_table",
        deps=[upstream_table],
        automation_condition=_get_table_condition(),
        code_version="3",
        tags=_TABLE_TAG,
    )
    def my_table_v3():
        return 2

    defs_v3 = Definitions(assets=[upstream_table, my_table_v3])
    result = evaluate_automation_conditions(
        defs=defs_v3, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("my_table")) == 1


def test_table_not_blocked_by_external_source_asset():
    """Tables should NOT be blocked by unmaterialized external source assets."""
    external_source = AssetSpec("external_feed")

    @asset(
        deps=[AssetSpec("external_feed")],
        automation_condition=_get_table_condition(),
        code_version="1",
        tags=_TABLE_TAG,
    )
    def my_table():
        return 1

    instance = DagsterInstance.ephemeral()
    defs = Definitions(assets=[external_source, my_table])

    # Table is newly_missing, should be requested despite external source
    # never having been materialized or observed
    result = evaluate_automation_conditions(defs=defs, instance=instance)
    assert result.get_num_requested(AssetKey("my_table")) == 1


def test_table_view_table_chain():
    """Core test: Table -> View -> Table chain.

    When upstream_table is materialized:
    - intermediate_view should NOT be requested (it's a view)
    - downstream_table SHOULD be requested (sees through the view)
    """

    @asset(tags=_TABLE_TAG)
    def upstream_table():
        return 1

    @asset(
        deps=[upstream_table],
        automation_condition=_get_view_condition(),
        tags=_VIEW_TAG,
    )
    def intermediate_view():
        return 2

    @asset(
        deps=[intermediate_view],
        automation_condition=_get_table_condition(),
        tags=_TABLE_TAG,
    )
    def downstream_table():
        return 3

    instance = DagsterInstance.ephemeral()
    all_assets = [upstream_table, intermediate_view, downstream_table]
    defs = Definitions(assets=all_assets)

    materialize(assets=all_assets, instance=instance)
    result = evaluate_automation_conditions(defs=defs, instance=instance)
    assert result.total_requested == 0

    materialize(assets=[upstream_table], instance=instance, selection=[upstream_table])

    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("intermediate_view")) == 0
    assert result.get_num_requested(AssetKey("downstream_table")) == 1


def test_double_view_chain():
    """Table -> View -> View -> Table chain.

    Tests that the ancestor lookthrough handles multiple consecutive views.
    """

    @asset(tags=_TABLE_TAG)
    def source_table():
        return 1

    @asset(
        deps=[source_table], automation_condition=_get_view_condition(), tags=_VIEW_TAG
    )
    def view_a():
        return 2

    @asset(deps=[view_a], automation_condition=_get_view_condition(), tags=_VIEW_TAG)
    def view_b():
        return 3

    @asset(deps=[view_b], automation_condition=_get_table_condition(), tags=_TABLE_TAG)
    def target_table():
        return 4

    instance = DagsterInstance.ephemeral()
    all_assets = [source_table, view_a, view_b, target_table]
    defs = Definitions(assets=all_assets)

    materialize(assets=all_assets, instance=instance)
    result = evaluate_automation_conditions(defs=defs, instance=instance)

    materialize(assets=[source_table], instance=instance, selection=[source_table])
    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )

    assert result.get_num_requested(AssetKey("view_a")) == 0
    assert result.get_num_requested(AssetKey("view_b")) == 0
    assert result.get_num_requested(AssetKey("target_table")) == 1


def test_update_propagates_through_view_between_tables():
    """Table -> Table -> View -> Table chain.

    When source_table is updated:
    - middle_table sees the direct dep update and is requested
    - will_be_requested() makes middle_table visible to intervening_view's deps
    - downstream_table's ancestor lookthrough sees middle_table through the view
    - All tables in the chain are correctly requested
    """

    @asset(tags=_TABLE_TAG)
    def source_table():
        return 1

    @asset(
        deps=[source_table],
        automation_condition=_get_table_condition(),
        tags=_TABLE_TAG,
    )
    def middle_table():
        return 2

    @asset(
        deps=[middle_table],
        automation_condition=_get_view_condition(),
        tags=_VIEW_TAG,
    )
    def intervening_view():
        return 3

    @asset(
        deps=[intervening_view],
        automation_condition=_get_table_condition(),
        tags=_TABLE_TAG,
    )
    def downstream_table():
        return 4

    instance = DagsterInstance.ephemeral()
    all_assets = [source_table, middle_table, intervening_view, downstream_table]
    defs = Definitions(assets=all_assets)

    materialize(assets=all_assets, instance=instance)
    result = evaluate_automation_conditions(defs=defs, instance=instance)
    assert result.total_requested == 0

    # Update only source_table
    materialize(assets=[source_table], instance=instance, selection=[source_table])

    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )

    # middle_table should be requested (direct dep updated)
    assert result.get_num_requested(AssetKey("middle_table")) == 1
    # intervening_view should NOT be requested (view ignores upstream updates)
    assert result.get_num_requested(AssetKey("intervening_view")) == 0
    # downstream_table SHOULD be requested — ancestor lookthrough sees
    # middle_table (will_be_requested) through intervening_view
    assert result.get_num_requested(AssetKey("downstream_table")) == 1


def test_view_not_requested_on_execution_failure():
    """Views should NOT be re-requested just because their last execution failed.

    A failed dbt asset waits for a manual re-run or a new trigger.
    """

    @asset(tags=_TABLE_TAG)
    def upstream_table():
        return 1

    @asset(
        key="my_view",
        deps=[upstream_table],
        automation_condition=_get_view_condition(),
        tags=_VIEW_TAG,
    )
    def my_view_ok():
        return 2

    instance = DagsterInstance.ephemeral()
    all_assets = [upstream_table, my_view_ok]
    defs = Definitions(assets=all_assets)

    # Initial materialization succeeds
    materialize(assets=all_assets, instance=instance)
    result = evaluate_automation_conditions(defs=defs, instance=instance)
    assert result.get_num_requested(AssetKey("my_view")) == 0

    # Redefine the view to raise an error
    @asset(
        key="my_view",
        deps=[upstream_table],
        automation_condition=_get_view_condition(),
        tags=_VIEW_TAG,
    )
    def my_view_fails():
        raise Exception("intentional failure")

    defs_fail = Definitions(assets=[upstream_table, my_view_fails])
    materialize(
        assets=[my_view_fails],
        instance=instance,
        selection=[my_view_fails],
        raise_on_error=False,
    )

    result = evaluate_automation_conditions(
        defs=defs_fail, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("my_view")) == 0


def test_view_requested_on_code_version_change():
    """Views SHOULD be requested when their code version changes."""

    @asset(tags=_TABLE_TAG)
    def upstream_table():
        return 1

    @asset(
        deps=[upstream_table],
        automation_condition=_get_view_condition(),
        code_version="1",
        tags=_VIEW_TAG,
    )
    def my_view():
        return 2

    instance = DagsterInstance.ephemeral()
    all_assets = [upstream_table, my_view]
    defs = Definitions(assets=all_assets)

    materialize(assets=all_assets, instance=instance)
    result = evaluate_automation_conditions(defs=defs, instance=instance)
    assert result.get_num_requested(AssetKey("my_view")) == 0

    # Simulate code version change by redefining with new version
    @asset(
        key="my_view",
        deps=[upstream_table],
        automation_condition=_get_view_condition(),
        code_version="2",
        tags=_VIEW_TAG,
    )
    def my_view_v2():
        return 2

    defs_v2 = Definitions(assets=[upstream_table, my_view_v2])
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("my_view")) == 1


def test_view_not_blocked_by_external_source_asset():
    """Views should NOT be blocked by unmaterialized external source assets.

    Without .ignore(_EXTERNAL_SOURCE_SELECTION) on the any_deps_missing guard,
    an external source asset (SourceAsset) that has never been materialized or
    observed would cause any_deps_missing() to be true, permanently blocking
    downstream automation.

    This test verifies the ignore is still necessary by testing both:
    - The current condition (with ignore) works correctly
    - eager() (without ignore) would block the view
    """
    external_source = AssetSpec("external_feed")

    @asset(
        deps=[AssetSpec("external_feed")],
        automation_condition=_get_view_condition(),
        code_version="1",
        tags=_VIEW_TAG,
    )
    def my_view():
        return 1

    instance = DagsterInstance.ephemeral()
    defs = Definitions(assets=[external_source, my_view])

    # Initial: view is newly_missing, should be requested despite
    # external_feed never having been materialized or observed
    result = evaluate_automation_conditions(defs=defs, instance=instance)
    assert result.get_num_requested(AssetKey("my_view")) == 1


def test_view_blocked_by_external_source_without_ignore():
    """Confirms that eager() (no source ignore) WOULD block on external sources.

    This is the counter-test: using AutomationCondition.eager() which has
    unfiltered any_deps_missing(), the view should be blocked when the
    external source has no materialization/observation records.
    """
    external_source = AssetSpec("external_feed")

    @asset(
        deps=[AssetSpec("external_feed")],
        automation_condition=AutomationCondition.eager(),
        tags=_VIEW_TAG,
    )
    def my_view():
        return 1

    instance = DagsterInstance.ephemeral()
    defs = Definitions(assets=[external_source, my_view])

    # eager() has unfiltered any_deps_missing — external source blocks the view
    result = evaluate_automation_conditions(defs=defs, instance=instance)
    assert result.get_num_requested(AssetKey("my_view")) == 0


def test_view_code_version_change_after_failed_materialization():
    """Views should still detect code_version_changed after a failed materialization.

    Scenario:
    1. View materialized with code_version="1" — success
    2. View is re-run and FAILS
    3. The failure is not re-requested; a manual re-run succeeds
    4. Code version changes to "2"
    5. code_version_changed should detect this and request the view

    This tests whether the .since() reset from the recovery materialization
    (newly_updated) properly allows code_version_changed to fire on the
    next evaluation.
    """

    @asset(tags=_TABLE_TAG)
    def upstream_table():
        return 1

    @asset(
        key="my_view",
        deps=[upstream_table],
        automation_condition=_get_view_condition(),
        code_version="1",
        tags=_VIEW_TAG,
    )
    def my_view_v1():
        return 2

    instance = DagsterInstance.ephemeral()
    all_assets = [upstream_table, my_view_v1]
    defs = Definitions(assets=all_assets)

    # Step 1: Initial materialization succeeds
    materialize(assets=all_assets, instance=instance)
    result = evaluate_automation_conditions(defs=defs, instance=instance)
    assert result.get_num_requested(AssetKey("my_view")) == 0

    # Step 2: View execution fails
    @asset(
        key="my_view",
        deps=[upstream_table],
        automation_condition=_get_view_condition(),
        code_version="1",
        tags=_VIEW_TAG,
    )
    def my_view_fails():
        raise Exception("intentional failure")

    defs_fail = Definitions(assets=[upstream_table, my_view_fails])
    materialize(
        assets=[my_view_fails],
        instance=instance,
        selection=[my_view_fails],
        raise_on_error=False,
    )

    # Step 3: the failure alone does not re-request the view
    result = evaluate_automation_conditions(
        defs=defs_fail, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("my_view")) == 0

    # Simulate recovery: re-materialize successfully with code_version="1"
    materialize(assets=[my_view_v1], instance=instance, selection=[my_view_v1])
    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("my_view")) == 0

    # Step 4-5: Code version changes to "2" — should be requested
    @asset(
        key="my_view",
        deps=[upstream_table],
        automation_condition=_get_view_condition(),
        code_version="2",
        tags=_VIEW_TAG,
    )
    def my_view_v2():
        return 2

    defs_v2 = Definitions(assets=[upstream_table, my_view_v2])
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("my_view")) == 1


def test_view_code_version_change_without_intermediate_materialization():
    """Views should detect code_version_changed even when the view was
    requested but never actually materialized between version changes.

    Scenario:
    1. View materialized with code_version="1" — success
    2. Code version changes to "2"
    3. Evaluation: view is requested (code_version_changed fires)
    4. View is NOT materialized (request was made but mat didn't happen)
    5. Code version changes to "3"
    6. Evaluation: view should still be requested

    This tests whether newly_requested resetting .since() prevents
    code_version_changed from firing on subsequent evaluations when the
    view was never actually materialized with the new code.
    """

    @asset(tags=_TABLE_TAG)
    def upstream_table():
        return 1

    @asset(
        key="my_view",
        deps=[upstream_table],
        automation_condition=_get_view_condition(),
        code_version="1",
        tags=_VIEW_TAG,
    )
    def my_view_v1():
        return 2

    instance = DagsterInstance.ephemeral()
    all_assets = [upstream_table, my_view_v1]
    defs = Definitions(assets=all_assets)

    # Step 1: Initial materialization
    materialize(assets=all_assets, instance=instance)
    result = evaluate_automation_conditions(defs=defs, instance=instance)
    assert result.get_num_requested(AssetKey("my_view")) == 0

    # Step 2-3: Code version changes to "2", view is requested
    @asset(
        key="my_view",
        deps=[upstream_table],
        automation_condition=_get_view_condition(),
        code_version="2",
        tags=_VIEW_TAG,
    )
    def my_view_v2():
        return 2

    defs_v2 = Definitions(assets=[upstream_table, my_view_v2])
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("my_view")) == 1

    # Step 4: View is NOT materialized (simulating request without execution)
    # Step 5-6: Code version changes to "3", should still be requested
    @asset(
        key="my_view",
        deps=[upstream_table],
        automation_condition=_get_view_condition(),
        code_version="3",
        tags=_VIEW_TAG,
    )
    def my_view_v3():
        return 2

    defs_v3 = Definitions(assets=[upstream_table, my_view_v3])
    result = evaluate_automation_conditions(
        defs=defs_v3, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("my_view")) == 1


def test_view_code_version_change_detected_after_second_materialization():
    """Views should detect code_version_changed across multiple
    materialize-then-change cycles.

    Scenario:
    1. View materialized with code_version="1"
    2. Code changes to "2" → requested and materialized
    3. Code changes to "3" → should be requested again

    This ensures the .since() properly resets and re-fires across
    consecutive code version changes that are each followed by
    successful materializations.
    """

    @asset(tags=_TABLE_TAG)
    def upstream_table():
        return 1

    @asset(
        key="my_view",
        deps=[upstream_table],
        automation_condition=_get_view_condition(),
        code_version="1",
        tags=_VIEW_TAG,
    )
    def my_view_v1():
        return 2

    instance = DagsterInstance.ephemeral()
    all_assets = [upstream_table, my_view_v1]
    defs_v1 = Definitions(assets=all_assets)

    # Cycle 1: materialize v1
    materialize(assets=all_assets, instance=instance)
    result = evaluate_automation_conditions(defs=defs_v1, instance=instance)
    assert result.get_num_requested(AssetKey("my_view")) == 0

    # Cycle 2: change to v2, request and materialize
    @asset(
        key="my_view",
        deps=[upstream_table],
        automation_condition=_get_view_condition(),
        code_version="2",
        tags=_VIEW_TAG,
    )
    def my_view_v2():
        return 2

    defs_v2 = Definitions(assets=[upstream_table, my_view_v2])
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("my_view")) == 1

    # Materialize with v2
    materialize(assets=[my_view_v2], instance=instance, selection=[my_view_v2])
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("my_view")) == 0

    # Cycle 3: change to v3 — should be requested
    @asset(
        key="my_view",
        deps=[upstream_table],
        automation_condition=_get_view_condition(),
        code_version="3",
        tags=_VIEW_TAG,
    )
    def my_view_v3():
        return 2

    defs_v3 = Definitions(assets=[upstream_table, my_view_v3])
    result = evaluate_automation_conditions(
        defs=defs_v3, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("my_view")) == 1


def test_view_code_version_change_blocked_by_missing_deps_then_unblocked():
    """code_version_changed should fire once deps become available, even if
    the code version changed while deps were missing.

    Scenario:
    1. View materialized with code_version="1" (upstream present)
    2. New upstream dep is added (missing — never materialized)
    3. Code version changes to "2"
    4. Evaluation: code_version_changed is true BUT any_deps_missing blocks
    5. Missing dep is materialized
    6. Evaluation: code_version_changed should still be detected

    This tests whether the .since() mechanism preserves the
    code_version_changed state across ticks where the request was blocked
    by an external guard (any_deps_missing).
    """

    @asset(tags=_TABLE_TAG)
    def upstream_a():
        return 1

    @asset(
        key="my_view",
        deps=[upstream_a],
        automation_condition=_get_view_condition(),
        code_version="1",
        tags=_VIEW_TAG,
    )
    def my_view_v1():
        return 2

    instance = DagsterInstance.ephemeral()
    defs = Definitions(assets=[upstream_a, my_view_v1])

    # Step 1: Materialize everything
    materialize(assets=[upstream_a, my_view_v1], instance=instance)
    result = evaluate_automation_conditions(defs=defs, instance=instance)
    assert result.get_num_requested(AssetKey("my_view")) == 0

    # Step 2-3: Add a new upstream dep and change code version
    @asset(tags=_TABLE_TAG)
    def upstream_b():
        return 10

    @asset(
        key="my_view",
        deps=[upstream_a, upstream_b],
        automation_condition=_get_view_condition(),
        code_version="2",
        tags=_VIEW_TAG,
    )
    def my_view_v2():
        return 2

    defs_v2 = Definitions(assets=[upstream_a, upstream_b, my_view_v2])

    # Step 4: upstream_b is missing → should block the request
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("my_view")) == 0

    # Step 5: Materialize the missing dep
    materialize(assets=[upstream_b], instance=instance, selection=[upstream_b])

    # Step 6: Now code_version_changed should fire
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("my_view")) == 1


def test_view_not_blocked_by_parent_pending_code_version():
    """A view must recompile on its own code_version change even when a
    direct parent has a pending code-version change.
    """

    @asset(key="upstream_table", tags=_TABLE_TAG, code_version="1")
    def upstream_table_v1():
        return 1

    @asset(
        key="my_view",
        deps=[upstream_table_v1],
        automation_condition=_get_view_condition(),
        code_version="1",
        tags=_VIEW_TAG,
    )
    def my_view_v1():
        return 2

    instance = DagsterInstance.ephemeral()
    defs_v1 = Definitions(assets=[upstream_table_v1, my_view_v1])
    materialize(assets=[upstream_table_v1, my_view_v1], instance=instance)
    result = evaluate_automation_conditions(defs=defs_v1, instance=instance)
    assert result.get_num_requested(AssetKey("my_view")) == 0

    @asset(key="upstream_table", tags=_TABLE_TAG, code_version="2")
    def upstream_table_v2():
        return 1

    @asset(
        key="my_view",
        deps=[upstream_table_v2],
        automation_condition=_get_view_condition(),
        code_version="2",
        tags=_VIEW_TAG,
    )
    def my_view_v2():
        return 2

    defs_v2 = Definitions(assets=[upstream_table_v2, my_view_v2])
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("my_view")) == 1


def test_table_not_blocked_by_parent_pending_code_version():
    """A table must re-materialize on its own code_version change even when
    a direct parent has a pending code-version change. The previous
    dep-code-version gate captured phantom SINCE memory and produced
    permanent deadlocks on FRESH deps; intra-build dbt DAG ordering plus
    ``any_deps_in_progress`` / ``any_deps_missing`` already cover the
    in-CL race.
    """

    @asset(key="upstream_table", tags=_TABLE_TAG, code_version="1")
    def upstream_table_v1():
        return 1

    @asset(
        key="my_table",
        deps=[upstream_table_v1],
        automation_condition=_get_table_condition(),
        code_version="1",
        tags=_TABLE_TAG,
    )
    def my_table_v1():
        return 2

    instance = DagsterInstance.ephemeral()
    defs_v1 = Definitions(assets=[upstream_table_v1, my_table_v1])
    materialize(assets=[upstream_table_v1, my_table_v1], instance=instance)
    result = evaluate_automation_conditions(defs=defs_v1, instance=instance)
    assert result.get_num_requested(AssetKey("my_table")) == 0

    @asset(key="upstream_table", tags=_TABLE_TAG, code_version="2")
    def upstream_table_v2():
        return 1

    @asset(
        key="my_table",
        deps=[upstream_table_v2],
        automation_condition=_get_table_condition(),
        code_version="2",
        tags=_TABLE_TAG,
    )
    def my_table_v2():
        return 2

    defs_v2 = Definitions(assets=[upstream_table_v2, my_table_v2])
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("my_table")) == 1


class TestKipptafDbtAssets:
    """Integration tests using the real kipptaf dbt manifest.

    Validates that the CustomDagsterDbtTranslator correctly tags assets
    with dagster/materialized and that automation conditions are assigned
    based on the actual dbt project structure.
    """

    @pytest.fixture(scope="class")
    def all_dbt_assets(self):
        from teamster.code_locations.kipptaf.dbt.assets import assets

        return assets

    @pytest.fixture(scope="class")
    def all_specs(self, all_dbt_assets):
        return [s for asset_def in all_dbt_assets for s in asset_def.specs]

    @pytest.fixture(scope="class")
    def specs_by_key(self, all_specs):
        return {s.key: s for s in all_specs}

    @pytest.fixture(scope="class")
    def view_specs(self, all_specs):
        return [s for s in all_specs if s.tags.get("dagster/materialized") == "view"]

    @pytest.fixture(scope="class")
    def table_specs(self, all_specs):
        return [s for s in all_specs if s.tags.get("dagster/materialized") == "table"]

    def test_all_models_tagged_with_materialized(self, all_specs):
        """Every dbt model spec should have a dagster/materialized tag."""
        for spec in all_specs:
            assert "dagster/materialized" in spec.tags, (
                f"{spec.key} missing dagster/materialized tag"
            )

    def test_materialized_tag_values(self, view_specs, table_specs, all_specs):
        """The materialized tag should only contain known dbt materialization values."""
        all_values = {s.tags["dagster/materialized"] for s in all_specs}
        known = {"view", "table", "incremental", "ephemeral", "seed", "snapshot"}
        assert all_values <= known, (
            f"Unexpected materialized values: {all_values - known}"
        )
        assert len(view_specs) > 0, "Expected at least one view model"
        assert len(table_specs) > 0, "Expected at least one table model"

    @pytest.fixture(scope="class")
    def manifest(self):
        import json

        from teamster.code_locations.kipptaf import DBT_PROJECT

        return json.loads(DBT_PROJECT.manifest_path.read_text())

    @pytest.fixture(scope="class")
    def nodes_by_name(self, manifest):
        return {props["name"]: props for props in manifest["nodes"].values()}

    def test_most_views_have_automation_condition(self, view_specs):
        """Most view models should have an automation condition assigned.

        Some may be explicitly disabled via dbt meta (enabled: false).
        """
        with_condition = [s for s in view_specs if s.automation_condition is not None]
        without_condition = [s for s in view_specs if s.automation_condition is None]

        assert len(with_condition) > len(without_condition), (
            f"Most views should have conditions: "
            f"{len(with_condition)} with vs {len(without_condition)} without"
        )

    def test_most_tables_have_automation_condition(self, table_specs):
        """Most table models should have an automation condition assigned.

        Some may be explicitly disabled via dbt meta (enabled: false).
        """
        with_condition = [s for s in table_specs if s.automation_condition is not None]
        without_condition = [s for s in table_specs if s.automation_condition is None]

        assert len(with_condition) > len(without_condition), (
            f"Most tables should have conditions: "
            f"{len(with_condition)} with vs {len(without_condition)} without"
        )

    def test_view_selection_matches_view_tagged_specs(
        self, all_specs, view_specs, table_specs
    ):
        """The dagster/materialized tag should cleanly separate views from tables.

        Validates that _VIEW_SELECTION (tag-based) would correctly partition
        the asset graph by checking that no spec is tagged as both.
        """
        view_keys = {s.key for s in view_specs}
        table_keys = {s.key for s in table_specs}

        assert view_keys.isdisjoint(table_keys), (
            "No asset should be tagged as both view and table"
        )

        all_keys = {s.key for s in all_specs}
        tagged_keys = view_keys | table_keys
        untagged = {
            s.key
            for s in all_specs
            if s.tags.get("dagster/materialized") not in ("view", "table")
        }

        assert len(tagged_keys) > len(untagged), (
            f"Most assets should be tagged view or table: "
            f"{len(tagged_keys)} tagged vs {len(untagged)} other"
        )

        assert tagged_keys | untagged == all_keys

    def test_union_relations_views_get_union_relations_condition(self, nodes_by_name):
        """Views using union_relations should get dbt_union_relations_automation_condition.

        union_relations views have compiled SQL that locks columns at run time.
        They need recursive ancestor code_version_changed detection so they
        re-run when upstream model SQL changes after a deploy.
        """
        from teamster.libraries.dbt.dagster_dbt_translator import (
            CustomDagsterDbtTranslator,
        )

        translator = CustomDagsterDbtTranslator(code_location="kipptaf")
        union_relations_condition = dbt_union_relations_automation_condition()
        view_condition = dbt_view_automation_condition()

        union_relation_views = [
            (name, props)
            for name, props in nodes_by_name.items()
            if props.get("config", {}).get("materialized") == "view"
            and "union_relations" in props.get("raw_code", "")
        ]

        assert len(union_relation_views) >= 37, (
            f"Expected at least 37 union_relations views, found {len(union_relation_views)}. "
            f"If views were removed, update this threshold."
        )

        for name, props in union_relation_views:
            condition = translator.get_automation_condition(props)
            assert condition == union_relations_condition, (
                f"{name} is a union_relations view but did not get "
                f"union_relations condition"
            )

        # Verify non-union_relations views still get view condition
        regular_views = [
            (name, props)
            for name, props in nodes_by_name.items()
            if props.get("config", {}).get("materialized") == "view"
            and "union_relations" not in props.get("raw_code", "")
        ]
        for name, props in regular_views[:5]:
            condition = translator.get_automation_condition(props)
            if condition is not None:
                assert condition == view_condition, (
                    f"{name} is a regular view but got non-view condition"
                )

    def test_gpa_snapshots_get_cron_condition(self, nodes_by_name):
        """The two PowerSchool GPA snapshots must be on the 23:00 cron condition.

        A dbt snapshot's config.materialized is 'snapshot', not view or
        ephemeral, so both inherit dbt_table_automation_condition() by default.
        The two churn by different routes. gpa_cumulative depends on
        int_powerschool__gpa_cumulative, a table, so a plain
        any_deps_updated() fires on that table's own eager rebuilds.
        gpa_term is declared on the ephemeral
        int_powerschool__gpa_term_current, for which dagster-dbt makes no
        asset, so its Dagster dep is int_powerschool__gpa_term, a view, and
        _build_any_ancestor_updated follows views down to the district source
        tables. Both routes fired each snapshot about 143 times a day.
        Refs #5218.
        """
        from teamster.libraries.dbt.dagster_dbt_translator import (
            CustomDagsterDbtTranslator,
        )

        translator = CustomDagsterDbtTranslator(
            code_location="kipptaf", local_timezone="America/New_York"
        )
        expected = dbt_cron_automation_condition(
            "0 23 * * *", cron_timezone="America/New_York"
        )

        for name in (
            "snapshot_powerschool__gpa_term",
            "snapshot_powerschool__gpa_cumulative",
        ):
            props = nodes_by_name[name]

            assert props["config"]["materialized"] == "snapshot", (
                f"{name} is no longer a snapshot; this test's premise is stale"
            )
            assert translator.get_automation_condition(props) == expected, (
                f"{name} did not get the 0 23 * * * cron condition"
            )
            # _get_dbt_meta or-shorts the whole top-level meta dict, so
            # automation_condition and asset_key must sit on the same side.
            # A misplaced key drops the explicit asset_key and the resolved
            # key loses its 'powerschool' segment.
            assert translator.get_asset_key(props) == AssetKey(
                ["kipptaf", "powerschool", name]
            ), f"{name} lost its explicit asset_key"

    def test_adp_workers_staging_blocks_on_failed_deps(self, nodes_by_name):
        """ADP workers staging must not build over a failed ADP partition.

        dbt merges meta one level deep, so the model's dagster block replaces
        the folder's; the model restates group to keep the asset's group.
        """
        from teamster.libraries.dbt.dagster_dbt_translator import (
            CustomDagsterDbtTranslator,
        )

        translator = CustomDagsterDbtTranslator(
            code_location="kipptaf", local_timezone="America/New_York"
        )
        props = nodes_by_name["stg_adp_workforce_now__workers"]

        assert props["config"]["meta"]["dagster"]["group"] == "adp_workforce_now"
        assert translator.get_automation_condition(props) == with_failed_deps_guard(
            dbt_table_automation_condition()
        )
        assert translator.get_asset_key(props) == AssetKey(
            ["kipptaf", "adp_workforce_now", "stg_adp_workforce_now__workers"]
        )

    def test_table_view_table_chain_exists_in_kipptaf(self, all_specs, specs_by_key):
        """Find and validate a real table→view→table chain in kipptaf.

        Searches the asset graph for a table whose dep is a view whose dep
        is another table, then verifies all three have the expected tags.
        """
        chain_found = False

        for spec in all_specs:
            if spec.tags.get("dagster/materialized") != "table":
                continue

            for dep in spec.deps:
                view_spec = specs_by_key.get(dep.asset_key)
                if (
                    view_spec is None
                    or view_spec.tags.get("dagster/materialized") != "view"
                ):
                    continue

                for grandparent_dep in view_spec.deps:
                    gp_spec = specs_by_key.get(grandparent_dep.asset_key)
                    if (
                        gp_spec is not None
                        and gp_spec.tags.get("dagster/materialized") == "table"
                    ):
                        chain_found = True

                        assert gp_spec.tags["dagster/materialized"] == "table"
                        assert view_spec.tags["dagster/materialized"] == "view"
                        assert spec.tags["dagster/materialized"] == "table"

                        assert gp_spec.automation_condition is not None
                        assert view_spec.automation_condition is not None
                        assert spec.automation_condition is not None
                        break

                if chain_found:
                    break
            if chain_found:
                break

        assert chain_found, "No table→view→table chain found in kipptaf dbt assets"


class TestKipptafChainTopologies:
    """Integration tests using real kipptaf dbt model topologies.

    Each test mirrors a real dependency chain found in the kipptaf manifest,
    using stub @asset functions with matching keys, tags, and conditions
    derived from the CustomDagsterDbtTranslator.
    """

    @pytest.fixture(scope="class")
    def manifest(self):
        import json

        from teamster.code_locations.kipptaf import DBT_PROJECT

        return json.loads(DBT_PROJECT.manifest_path.read_text())

    @pytest.fixture(scope="class")
    def translator(self):
        from teamster.libraries.dbt.dagster_dbt_translator import (
            CustomDagsterDbtTranslator,
        )

        return CustomDagsterDbtTranslator(code_location="kipptaf")

    @pytest.fixture(scope="class")
    def nodes_by_name(self, manifest):
        return {props["name"]: props for props in manifest["nodes"].values()}

    def _get_node(self, nodes_by_name: dict, name: str) -> dict:
        if name not in nodes_by_name:
            pytest.skip(
                f"Model '{name}' not found in kipptaf manifest (may have been renamed or removed)"
            )
        return nodes_by_name[name]

    def test_kipptaf_view_not_requested_on_upstream_update(
        self, translator, nodes_by_name
    ):
        """Real topology: stg_smartrecruiters__applications (table) →
        rpt_tableau__smartrecruiters (view).

        View should NOT be requested when the upstream table is updated.
        """
        upstream_props = self._get_node(
            nodes_by_name, "stg_smartrecruiters__applications"
        )
        view_props = self._get_node(nodes_by_name, "rpt_tableau__smartrecruiters")

        @asset(
            key=["kipptaf", "stg_smartrecruiters__applications"],
            tags=translator.get_tags(upstream_props),
        )
        def stg_smartrecruiters__applications():
            return 1

        @asset(
            key=["kipptaf", "rpt_tableau__smartrecruiters"],
            deps=[stg_smartrecruiters__applications],
            automation_condition=translator.get_automation_condition(view_props),
            tags=translator.get_tags(view_props),
        )
        def rpt_tableau__smartrecruiters():
            return 2

        instance = DagsterInstance.ephemeral()
        all_assets = [stg_smartrecruiters__applications, rpt_tableau__smartrecruiters]
        defs = Definitions(assets=all_assets)

        materialize(assets=all_assets, instance=instance)
        result = evaluate_automation_conditions(defs=defs, instance=instance)
        assert result.total_requested == 0

        materialize(
            assets=[stg_smartrecruiters__applications],
            instance=instance,
            selection=[stg_smartrecruiters__applications],
        )
        result = evaluate_automation_conditions(
            defs=defs, instance=instance, cursor=result.cursor
        )
        assert (
            result.get_num_requested(
                AssetKey(["kipptaf", "rpt_tableau__smartrecruiters"])
            )
            == 0
        )

    def test_kipptaf_table_requested_on_upstream_update(
        self, translator, nodes_by_name
    ):
        """Real topology: stg_renlearn__star (table) →
        int_assessments__benchmark_scores (table).

        Downstream table should be requested when upstream table is updated.
        """
        upstream_props = self._get_node(nodes_by_name, "stg_renlearn__star")
        downstream_props = self._get_node(
            nodes_by_name, "int_assessments__benchmark_scores"
        )

        @asset(
            key=["kipptaf", "stg_renlearn__star"],
            tags=translator.get_tags(upstream_props),
        )
        def stg_renlearn__star():
            return 1

        @asset(
            key=["kipptaf", "int_assessments__benchmark_scores"],
            deps=[stg_renlearn__star],
            automation_condition=translator.get_automation_condition(downstream_props),
            tags=translator.get_tags(downstream_props),
        )
        def int_assessments__benchmark_scores():
            return 2

        instance = DagsterInstance.ephemeral()
        all_assets = [stg_renlearn__star, int_assessments__benchmark_scores]
        defs = Definitions(assets=all_assets)

        materialize(assets=all_assets, instance=instance)
        result = evaluate_automation_conditions(defs=defs, instance=instance)

        materialize(
            assets=[stg_renlearn__star],
            instance=instance,
            selection=[stg_renlearn__star],
        )
        result = evaluate_automation_conditions(
            defs=defs, instance=instance, cursor=result.cursor
        )
        assert (
            result.get_num_requested(
                AssetKey(["kipptaf", "int_assessments__benchmark_scores"])
            )
            == 1
        )

    def test_kipptaf_table_view_table_chain(self, translator, nodes_by_name):
        """Real topology: stg_kippadb__standardized_test (table) →
        int_kippadb__standardized_test (view) →
        int_kippadb__standardized_test_unpivot (table).

        View should NOT be requested; downstream table SHOULD be requested.
        """
        source_props = self._get_node(nodes_by_name, "stg_kippadb__standardized_test")
        view_props = self._get_node(nodes_by_name, "int_kippadb__standardized_test")
        target_props = self._get_node(
            nodes_by_name, "int_kippadb__standardized_test_unpivot"
        )

        @asset(
            key=["kipptaf", "stg_kippadb__standardized_test"],
            tags=translator.get_tags(source_props),
        )
        def stg_kippadb__standardized_test():
            return 1

        @asset(
            key=["kipptaf", "int_kippadb__standardized_test"],
            deps=[stg_kippadb__standardized_test],
            automation_condition=translator.get_automation_condition(view_props),
            tags=translator.get_tags(view_props),
        )
        def int_kippadb__standardized_test():
            return 2

        @asset(
            key=["kipptaf", "int_kippadb__standardized_test_unpivot"],
            deps=[int_kippadb__standardized_test],
            automation_condition=translator.get_automation_condition(target_props),
            tags=translator.get_tags(target_props),
        )
        def int_kippadb__standardized_test_unpivot():
            return 3

        instance = DagsterInstance.ephemeral()
        all_assets = [
            stg_kippadb__standardized_test,
            int_kippadb__standardized_test,
            int_kippadb__standardized_test_unpivot,
        ]
        defs = Definitions(assets=all_assets)

        materialize(assets=all_assets, instance=instance)
        result = evaluate_automation_conditions(defs=defs, instance=instance)
        assert result.total_requested == 0

        materialize(
            assets=[stg_kippadb__standardized_test],
            instance=instance,
            selection=[stg_kippadb__standardized_test],
        )
        result = evaluate_automation_conditions(
            defs=defs, instance=instance, cursor=result.cursor
        )
        assert (
            result.get_num_requested(
                AssetKey(["kipptaf", "int_kippadb__standardized_test"])
            )
            == 0
        )
        assert (
            result.get_num_requested(
                AssetKey(["kipptaf", "int_kippadb__standardized_test_unpivot"])
            )
            == 1
        )

    def test_kipptaf_double_view_chain(self, translator, nodes_by_name):
        """Real topology: stg_google_sheets__reporting__terms (table) →
        int_google_sheets__dibels_expected_assessments (view) →
        int_assessments__dibels_all_assessments (view) →
        int_assessments__benchmark_scores (table).

        Both views should NOT be requested; target table SHOULD be requested.
        """
        source_props = self._get_node(
            nodes_by_name, "stg_google_sheets__reporting__terms"
        )
        view_a_props = self._get_node(
            nodes_by_name, "int_google_sheets__dibels_expected_assessments"
        )
        view_b_props = self._get_node(
            nodes_by_name, "int_assessments__dibels_all_assessments"
        )
        target_props = self._get_node(
            nodes_by_name, "int_assessments__benchmark_scores"
        )

        @asset(
            key=["kipptaf", "stg_google_sheets__reporting__terms"],
            tags=translator.get_tags(source_props),
        )
        def stg_google_sheets__reporting__terms():
            return 1

        @asset(
            key=["kipptaf", "int_google_sheets__dibels_expected_assessments"],
            deps=[stg_google_sheets__reporting__terms],
            automation_condition=translator.get_automation_condition(view_a_props),
            tags=translator.get_tags(view_a_props),
        )
        def int_google_sheets__dibels_expected_assessments():
            return 2

        @asset(
            key=["kipptaf", "int_assessments__dibels_all_assessments"],
            deps=[int_google_sheets__dibels_expected_assessments],
            automation_condition=translator.get_automation_condition(view_b_props),
            tags=translator.get_tags(view_b_props),
        )
        def int_assessments__dibels_all_assessments():
            return 3

        @asset(
            key=["kipptaf", "int_assessments__benchmark_scores"],
            deps=[int_assessments__dibels_all_assessments],
            automation_condition=translator.get_automation_condition(target_props),
            tags=translator.get_tags(target_props),
        )
        def int_assessments__benchmark_scores():
            return 4

        instance = DagsterInstance.ephemeral()
        all_assets = [
            stg_google_sheets__reporting__terms,
            int_google_sheets__dibels_expected_assessments,
            int_assessments__dibels_all_assessments,
            int_assessments__benchmark_scores,
        ]
        defs = Definitions(assets=all_assets)

        materialize(assets=all_assets, instance=instance)
        result = evaluate_automation_conditions(defs=defs, instance=instance)

        materialize(
            assets=[stg_google_sheets__reporting__terms],
            instance=instance,
            selection=[stg_google_sheets__reporting__terms],
        )
        result = evaluate_automation_conditions(
            defs=defs, instance=instance, cursor=result.cursor
        )

        assert (
            result.get_num_requested(
                AssetKey(["kipptaf", "int_google_sheets__dibels_expected_assessments"])
            )
            == 0
        )
        assert (
            result.get_num_requested(
                AssetKey(["kipptaf", "int_assessments__dibels_all_assessments"])
            )
            == 0
        )
        assert (
            result.get_num_requested(
                AssetKey(["kipptaf", "int_assessments__benchmark_scores"])
            )
            == 1
        )

    def test_kipptaf_update_propagates_through_view_between_tables(
        self, translator, nodes_by_name
    ):
        """Real topology: stg_google_forms__responses (table) →
        int_google_forms__form_responses (table) →
        int_surveys__staff_information_survey_pivot (view) →
        int_people__staff_roster_history (table).

        When source table is updated, middle table and downstream table should
        be requested; view should NOT be requested.
        """
        source_props = self._get_node(nodes_by_name, "stg_google_forms__responses")
        middle_props = self._get_node(nodes_by_name, "int_google_forms__form_responses")
        view_props = self._get_node(
            nodes_by_name, "int_surveys__staff_information_survey_pivot"
        )
        target_props = self._get_node(nodes_by_name, "int_people__staff_roster_history")

        @asset(
            key=["kipptaf", "stg_google_forms__responses"],
            tags=translator.get_tags(source_props),
        )
        def stg_google_forms__responses():
            return 1

        @asset(
            key=["kipptaf", "int_google_forms__form_responses"],
            deps=[stg_google_forms__responses],
            automation_condition=translator.get_automation_condition(middle_props),
            tags=translator.get_tags(middle_props),
        )
        def int_google_forms__form_responses():
            return 2

        @asset(
            key=["kipptaf", "int_surveys__staff_information_survey_pivot"],
            deps=[int_google_forms__form_responses],
            automation_condition=translator.get_automation_condition(view_props),
            tags=translator.get_tags(view_props),
        )
        def int_surveys__staff_information_survey_pivot():
            return 3

        @asset(
            key=["kipptaf", "int_people__staff_roster_history"],
            deps=[int_surveys__staff_information_survey_pivot],
            automation_condition=translator.get_automation_condition(target_props),
            tags=translator.get_tags(target_props),
        )
        def int_people__staff_roster_history():
            return 4

        instance = DagsterInstance.ephemeral()
        all_assets = [
            stg_google_forms__responses,
            int_google_forms__form_responses,
            int_surveys__staff_information_survey_pivot,
            int_people__staff_roster_history,
        ]
        defs = Definitions(assets=all_assets)

        materialize(assets=all_assets, instance=instance)
        result = evaluate_automation_conditions(defs=defs, instance=instance)
        assert result.total_requested == 0

        materialize(
            assets=[stg_google_forms__responses],
            instance=instance,
            selection=[stg_google_forms__responses],
        )
        result = evaluate_automation_conditions(
            defs=defs, instance=instance, cursor=result.cursor
        )

        assert (
            result.get_num_requested(
                AssetKey(["kipptaf", "int_google_forms__form_responses"])
            )
            == 1
        )
        assert (
            result.get_num_requested(
                AssetKey(["kipptaf", "int_surveys__staff_information_survey_pivot"])
            )
            == 0
        )
        assert (
            result.get_num_requested(
                AssetKey(["kipptaf", "int_people__staff_roster_history"])
            )
            == 1
        )

    def test_kipptaf_view_requested_on_code_version_change(
        self, translator, nodes_by_name
    ):
        """Real topology: stg_smartrecruiters__applications (table) →
        rpt_tableau__smartrecruiters (view).

        View should be requested when its code version changes.
        """
        upstream_props = self._get_node(
            nodes_by_name, "stg_smartrecruiters__applications"
        )
        view_props = self._get_node(nodes_by_name, "rpt_tableau__smartrecruiters")

        @asset(
            key=["kipptaf", "stg_smartrecruiters__applications"],
            tags=translator.get_tags(upstream_props),
        )
        def stg_smartrecruiters__applications():
            return 1

        @asset(
            key=["kipptaf", "rpt_tableau__smartrecruiters"],
            deps=[stg_smartrecruiters__applications],
            automation_condition=translator.get_automation_condition(view_props),
            code_version="1",
            tags=translator.get_tags(view_props),
        )
        def rpt_tableau__smartrecruiters():
            return 2

        instance = DagsterInstance.ephemeral()
        all_assets = [stg_smartrecruiters__applications, rpt_tableau__smartrecruiters]
        defs = Definitions(assets=all_assets)

        materialize(assets=all_assets, instance=instance)
        result = evaluate_automation_conditions(defs=defs, instance=instance)
        assert (
            result.get_num_requested(
                AssetKey(["kipptaf", "rpt_tableau__smartrecruiters"])
            )
            == 0
        )

        # Simulate code version change
        @asset(
            key=["kipptaf", "rpt_tableau__smartrecruiters"],
            deps=[stg_smartrecruiters__applications],
            automation_condition=translator.get_automation_condition(view_props),
            code_version="2",
            tags=translator.get_tags(view_props),
        )
        def rpt_tableau__smartrecruiters_v2():
            return 2

        defs_v2 = Definitions(
            assets=[stg_smartrecruiters__applications, rpt_tableau__smartrecruiters_v2]
        )
        result = evaluate_automation_conditions(
            defs=defs_v2, instance=instance, cursor=result.cursor
        )
        assert (
            result.get_num_requested(
                AssetKey(["kipptaf", "rpt_tableau__smartrecruiters"])
            )
            == 1
        )


def test_intacct_extract_not_triggered_by_people_update():
    """adp_payroll_date_group_code_csv should NOT trigger when
    int_people__staff_roster_history updates.

    The extract's deps are stg_adp_payroll__general_ledger_file (TABLE),
    rpt_gsheets__intacct_integration_file (VIEW), and
    stg_google_sheets__finance__payroll_code_mapping (TABLE). People table
    changes are not in that dep set and therefore invisible to the extract's
    automation condition.
    """
    _PARTITIONS = StaticPartitionsDefinition(["2024-01-01", "2024-01-02"])

    @asset(tags=_TABLE_TAG)
    def int_people__staff_roster_history():
        return 1

    @asset(partitions_def=_PARTITIONS, tags=_TABLE_TAG)
    def stg_adp_payroll__general_ledger_file():
        return 2

    @asset(tags=_TABLE_TAG)
    def stg_google_sheets__finance__payroll_code_mapping():
        return 3

    # VIEW: depends on both tables but is NOT a direct dep of the extract
    @asset(
        deps=[stg_adp_payroll__general_ledger_file, int_people__staff_roster_history],
        partitions_def=_PARTITIONS,
        tags=_VIEW_TAG,
    )
    def rpt_gsheets__intacct_integration_file():
        return 4

    # Extract deps: staging TABLE + VIEW + mapping TABLE (but NOT people TABLE)
    @asset(
        deps=[
            stg_adp_payroll__general_ledger_file,
            rpt_gsheets__intacct_integration_file,
            stg_google_sheets__finance__payroll_code_mapping,
        ],
        partitions_def=_PARTITIONS,
        automation_condition=AutomationCondition.eager(),
    )
    def adp_payroll_date_group_code_csv():
        return 5

    instance = DagsterInstance.ephemeral()
    all_assets = [
        int_people__staff_roster_history,
        stg_adp_payroll__general_ledger_file,
        stg_google_sheets__finance__payroll_code_mapping,
        rpt_gsheets__intacct_integration_file,
        adp_payroll_date_group_code_csv,
    ]
    defs = Definitions(assets=all_assets)

    # Stable baseline: materialize everything
    materialize(
        assets=[
            int_people__staff_roster_history,
            stg_google_sheets__finance__payroll_code_mapping,
        ],
        instance=instance,
        selection=[
            int_people__staff_roster_history,
            stg_google_sheets__finance__payroll_code_mapping,
        ],
    )
    for pk in ["2024-01-01", "2024-01-02"]:
        materialize(
            assets=[
                stg_adp_payroll__general_ledger_file,
                rpt_gsheets__intacct_integration_file,
                adp_payroll_date_group_code_csv,
            ],
            instance=instance,
            partition_key=pk,
        )

    result = evaluate_automation_conditions(defs=defs, instance=instance)
    assert result.total_requested == 0

    # Update people table — should NOT cascade to the extract
    materialize(
        assets=[int_people__staff_roster_history],
        instance=instance,
        selection=[int_people__staff_roster_history],
    )

    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("adp_payroll_date_group_code_csv")) == 0


def test_intacct_extract_partition_aware_on_payroll_update():
    """Updating one partition of stg_adp_payroll__general_ledger_file triggers
    only the matching partition of adp_payroll_date_group_code_csv, not all
    partitions.
    """
    _PARTITIONS = StaticPartitionsDefinition(["2024-01-01", "2024-01-02"])

    @asset(partitions_def=_PARTITIONS, tags=_TABLE_TAG)
    def stg_adp_payroll__general_ledger_file():
        return 1

    @asset(partitions_def=_PARTITIONS, tags=_VIEW_TAG)
    def rpt_gsheets__intacct_integration_file():
        return 2

    @asset(tags=_TABLE_TAG)
    def stg_google_sheets__finance__payroll_code_mapping():
        return 3

    @asset(
        deps=[
            stg_adp_payroll__general_ledger_file,
            rpt_gsheets__intacct_integration_file,
            stg_google_sheets__finance__payroll_code_mapping,
        ],
        partitions_def=_PARTITIONS,
        automation_condition=AutomationCondition.eager(),
    )
    def adp_payroll_date_group_code_csv():
        return 4

    instance = DagsterInstance.ephemeral()
    all_assets = [
        stg_adp_payroll__general_ledger_file,
        rpt_gsheets__intacct_integration_file,
        stg_google_sheets__finance__payroll_code_mapping,
        adp_payroll_date_group_code_csv,
    ]
    defs = Definitions(assets=all_assets)

    # Stable baseline: materialize all partitions + mapping table
    materialize(
        assets=[stg_google_sheets__finance__payroll_code_mapping],
        instance=instance,
        selection=[stg_google_sheets__finance__payroll_code_mapping],
    )
    for pk in ["2024-01-01", "2024-01-02"]:
        materialize(
            assets=[
                stg_adp_payroll__general_ledger_file,
                rpt_gsheets__intacct_integration_file,
                adp_payroll_date_group_code_csv,
            ],
            instance=instance,
            partition_key=pk,
        )

    result = evaluate_automation_conditions(defs=defs, instance=instance)
    assert result.total_requested == 0

    # Update only the "2024-01-01" partition of the staging table
    materialize(
        assets=[stg_adp_payroll__general_ledger_file],
        instance=instance,
        partition_key="2024-01-01",
    )

    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )
    # Exactly 1 partition requested — not both
    assert result.get_num_requested(AssetKey("adp_payroll_date_group_code_csv")) == 1


def test_table_held_while_dep_partition_failed():
    """A guarded table is not requested while any parent partition's latest
    attempt failed, stays held on later ticks, and is requested once that
    partition succeeds. The unguarded table shows the scenario would
    otherwise request.
    """
    _PARTITIONS = StaticPartitionsDefinition(["2024-01-01", "2024-01-02"])

    @asset(key="workers", partitions_def=_PARTITIONS, tags=_TABLE_TAG)
    def workers_ok():
        return 1

    @asset(key="workers", partitions_def=_PARTITIONS, tags=_TABLE_TAG)
    def workers_fails():
        raise Exception("intentional failure")

    @asset(
        deps=[workers_ok],
        automation_condition=with_failed_deps_guard(dbt_table_automation_condition()),
        tags=_TABLE_TAG,
    )
    def guarded():
        return 2

    @asset(
        deps=[workers_ok],
        automation_condition=dbt_table_automation_condition(),
        tags=_TABLE_TAG,
    )
    def unguarded():
        return 3

    instance = DagsterInstance.ephemeral()
    defs = Definitions(assets=[workers_ok, guarded, unguarded])

    for pk in ["2024-01-01", "2024-01-02"]:
        materialize(assets=[workers_ok], instance=instance, partition_key=pk)
    materialize(assets=[guarded, unguarded], instance=instance)

    result = evaluate_automation_conditions(defs=defs, instance=instance)
    assert result.total_requested == 0

    materialize(assets=[workers_ok], instance=instance, partition_key="2024-01-01")
    materialize(
        assets=[workers_fails],
        instance=instance,
        partition_key="2024-01-02",
        raise_on_error=False,
    )

    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("unguarded")) == 1
    assert result.get_num_requested(AssetKey("guarded")) == 0

    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("guarded")) == 0

    materialize(assets=[workers_ok], instance=instance, partition_key="2024-01-02")

    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("guarded")) == 1


def test_table_allow_missing_deps_builds_over_partition_gap():
    """A table with allow_missing_deps rebuilds when a dep partition lands even
    though an earlier dep partition was never materialized. The default table
    stays blocked on the gap for good (#6413).
    """
    _PARTITIONS = StaticPartitionsDefinition(["2024-01-01", "2024-01-02", "2024-01-03"])

    @asset(key="snapshot", partitions_def=_PARTITIONS, tags=_TABLE_TAG)
    def snapshot():
        return 1

    @asset(
        deps=[snapshot],
        automation_condition=dbt_table_automation_condition(allow_missing_deps=True),
        tags=_TABLE_TAG,
    )
    def gap_tolerant():
        return 2

    @asset(
        deps=[snapshot],
        automation_condition=dbt_table_automation_condition(),
        tags=_TABLE_TAG,
    )
    def gap_blocked():
        return 3

    instance = DagsterInstance.ephemeral()
    defs = Definitions(assets=[snapshot, gap_tolerant, gap_blocked])

    # 2024-01-02 is never materialized
    materialize(assets=[snapshot], instance=instance, partition_key="2024-01-01")
    materialize(assets=[gap_tolerant, gap_blocked], instance=instance)

    result = evaluate_automation_conditions(defs=defs, instance=instance)
    assert result.total_requested == 0

    materialize(assets=[snapshot], instance=instance, partition_key="2024-01-03")

    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("gap_tolerant")) == 1
    assert result.get_num_requested(AssetKey("gap_blocked")) == 0


def test_intacct_extract_all_partitions_on_mapping_update():
    """Updating stg_google_sheets__finance__payroll_code_mapping (non-partitioned)
    fans out to ALL partitions of adp_payroll_date_group_code_csv.

    The mapping table is non-partitioned; when it updates, eager() on the
    partitioned extract treats it as a cross-partition dependency change and
    requests every partition.
    """
    _PARTITIONS = StaticPartitionsDefinition(["2024-01-01", "2024-01-02"])

    @asset(partitions_def=_PARTITIONS, tags=_TABLE_TAG)
    def stg_adp_payroll__general_ledger_file():
        return 1

    @asset(partitions_def=_PARTITIONS, tags=_VIEW_TAG)
    def rpt_gsheets__intacct_integration_file():
        return 2

    @asset(tags=_TABLE_TAG)
    def stg_google_sheets__finance__payroll_code_mapping():
        return 3

    @asset(
        deps=[
            stg_adp_payroll__general_ledger_file,
            rpt_gsheets__intacct_integration_file,
            stg_google_sheets__finance__payroll_code_mapping,
        ],
        partitions_def=_PARTITIONS,
        automation_condition=AutomationCondition.eager(),
    )
    def adp_payroll_date_group_code_csv():
        return 4

    instance = DagsterInstance.ephemeral()
    all_assets = [
        stg_adp_payroll__general_ledger_file,
        rpt_gsheets__intacct_integration_file,
        stg_google_sheets__finance__payroll_code_mapping,
        adp_payroll_date_group_code_csv,
    ]
    defs = Definitions(assets=all_assets)

    # Stable baseline: materialize all partitions + mapping table
    materialize(
        assets=[stg_google_sheets__finance__payroll_code_mapping],
        instance=instance,
        selection=[stg_google_sheets__finance__payroll_code_mapping],
    )
    for pk in ["2024-01-01", "2024-01-02"]:
        materialize(
            assets=[
                stg_adp_payroll__general_ledger_file,
                rpt_gsheets__intacct_integration_file,
                adp_payroll_date_group_code_csv,
            ],
            instance=instance,
            partition_key=pk,
        )

    result = evaluate_automation_conditions(defs=defs, instance=instance)
    assert result.total_requested == 0

    # Update the non-partitioned mapping table
    materialize(
        assets=[stg_google_sheets__finance__payroll_code_mapping],
        instance=instance,
        selection=[stg_google_sheets__finance__payroll_code_mapping],
    )

    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )
    # All 2 partitions requested — fan-out from non-partitioned dep
    assert result.get_num_requested(AssetKey("adp_payroll_date_group_code_csv")) == 2


def _get_union_relations_condition() -> AutomationCondition:
    return dbt_union_relations_automation_condition()


def test_union_relations_view_not_triggered_by_upstream_data_update():
    """union_relations views should NOT refresh on upstream data-only updates.

    Unlike dbt_table_automation_condition, the union_relations condition does
    not include any_deps_updated. Re-materializing views on every upstream data
    refresh wastes Dagster credits and Kubernetes resources.

    Simulates: regional_table (table) → union_relations_view (view with
    union_relations condition). Materializing regional_table (data update,
    same code version) should NOT trigger the union_relations view.
    """

    @asset(tags=_TABLE_TAG)
    def regional_table():
        return 1

    @asset(
        deps=[regional_table],
        automation_condition=_get_union_relations_condition(),
        tags=_VIEW_TAG,
    )
    def union_relations_view():
        return 2

    instance = DagsterInstance.ephemeral()
    all_assets = [regional_table, union_relations_view]
    defs = Definitions(assets=all_assets)

    materialize(assets=all_assets, instance=instance)
    result = evaluate_automation_conditions(defs=defs, instance=instance)
    assert result.total_requested == 0

    # Data-only update (same code version) — should NOT trigger
    materialize(assets=[regional_table], instance=instance, selection=[regional_table])

    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(AssetKey("union_relations_view")) == 0


def _deploy(asset_name: str, code_version: str, tags: dict, deps=None):
    """Return a replacement asset simulating a deploy that bumps code_version."""

    @asset(key=asset_name, tags=tags, code_version=code_version, deps=deps)
    def _redeployed():
        return 1

    return _redeployed


def test_union_relations_view_waits_for_parent_code_change_to_land():
    """The wrapper must NOT rebuild on the deploy tick, when the parent table
    still has its old schema. It rebuilds on the tick the parent's
    post-deploy materialization lands, exactly once, and a later data-only
    refresh of the parent does not re-fire it (issue #4290: finalsite and
    amplify PM incidents).
    """

    @asset(tags=_TABLE_TAG, code_version="1")
    def regional_table():
        return 1

    @asset(
        deps=[regional_table],
        automation_condition=_get_union_relations_condition(),
        tags=_VIEW_TAG,
    )
    def union_relations_view():
        return 2

    instance = DagsterInstance.ephemeral()
    defs = Definitions(assets=[regional_table, union_relations_view])
    materialize(assets=[regional_table, union_relations_view], instance=instance)
    result = evaluate_automation_conditions(defs=defs, instance=instance)
    assert result.total_requested == 0

    regional_table_v2 = _deploy("regional_table", "2", _TABLE_TAG)
    defs_v2 = Definitions(assets=[regional_table_v2, union_relations_view])
    wrapper = AssetKey("union_relations_view")

    # Deploy tick: parent has the new code version but has not rebuilt
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(wrapper) == 0

    # Parent's post-deploy rebuild lands
    materialize(
        assets=[regional_table_v2, union_relations_view],
        instance=instance,
        selection=[regional_table_v2],
    )
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(wrapper) == 1

    # Trigger resets on the request
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(wrapper) == 0

    # Data-only refresh of the parent afterwards: no re-fire
    materialize(
        assets=[regional_table_v2, union_relations_view],
        instance=instance,
        selection=[regional_table_v2],
    )
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(wrapper) == 0


def test_union_relations_view_fires_when_table_behind_view_lands():
    """A table behind an intermediate view counts as a parent: the wrapper
    rebuilds when that table's post-deploy materialization lands, even though
    the intermediate view never rematerializes.

    Chain: staging_table (table) -> intermediate_view (view) -> wrapper.
    """

    @asset(tags=_TABLE_TAG, code_version="1")
    def staging_table():
        return 1

    @asset(
        deps=[staging_table],
        automation_condition=_get_view_condition(),
        tags=_VIEW_TAG,
    )
    def intermediate_view():
        return 2

    @asset(
        deps=[intermediate_view],
        automation_condition=_get_union_relations_condition(),
        tags=_VIEW_TAG,
    )
    def union_relations_view():
        return 3

    instance = DagsterInstance.ephemeral()
    all_assets = [staging_table, intermediate_view, union_relations_view]
    materialize(assets=all_assets, instance=instance)
    result = evaluate_automation_conditions(
        defs=Definitions(assets=all_assets), instance=instance
    )
    assert result.total_requested == 0

    staging_table_v2 = _deploy("staging_table", "2", _TABLE_TAG)
    assets_v2 = [staging_table_v2, intermediate_view, union_relations_view]
    defs_v2 = Definitions(assets=assets_v2)
    wrapper = AssetKey("union_relations_view")

    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(wrapper) == 0

    materialize(assets=assets_v2, instance=instance, selection=[staging_table_v2])
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(wrapper) == 1


def test_union_relations_view_fires_when_grandparent_change_reaches_parent():
    """Overgrad shape (issue #4290, second comment): the code change is two
    hops up, behind a parent table whose own code never changes. The wrapper
    must wait for the PARENT to rebuild, not just the changed grandparent.

    Chain: pivot (table, code change) -> admissions (table) -> wrapper.
    """

    @asset(tags=_TABLE_TAG, code_version="1")
    def pivot():
        return 1

    @asset(deps=[pivot], tags=_TABLE_TAG, code_version="1")
    def admissions():
        return 2

    @asset(
        deps=[admissions],
        automation_condition=_get_union_relations_condition(),
        tags=_VIEW_TAG,
    )
    def union_relations_view():
        return 3

    instance = DagsterInstance.ephemeral()
    all_assets = [pivot, admissions, union_relations_view]
    materialize(assets=all_assets, instance=instance)
    result = evaluate_automation_conditions(
        defs=Definitions(assets=all_assets), instance=instance
    )
    assert result.total_requested == 0

    pivot_v2 = _deploy("pivot", "2", _TABLE_TAG)
    assets_v2 = [pivot_v2, admissions, union_relations_view]
    defs_v2 = Definitions(assets=assets_v2)
    wrapper = AssetKey("union_relations_view")

    # Deploy tick
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(wrapper) == 0

    # Grandparent rebuilds; parent still carries the old schema
    materialize(assets=assets_v2, instance=instance, selection=[pivot_v2])
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(wrapper) == 0

    # Parent's data rebuild picks up the grandparent change
    materialize(assets=assets_v2, instance=instance, selection=[admissions])
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(wrapper) == 1


def test_union_relations_trigger_survives_stale_wrapper_run():
    """A wrapper materialization from a run that started before the parent
    landed (stale in-flight run, or a manual UI run) must not consume the
    trigger (issue #4290, overgrad mechanism).

    The ~any_deps_missing gate holds the wrapper back while
    other_regional_table is missing, which stands in for the
    ~any_deps_in_progress gate in prod.
    """

    @asset(tags=_TABLE_TAG, code_version="1")
    def regional_table():
        return 1

    @asset(tags=_TABLE_TAG)
    def other_regional_table():
        return 1

    @asset(
        deps=[regional_table, other_regional_table],
        automation_condition=_get_union_relations_condition(),
        tags=_VIEW_TAG,
    )
    def union_relations_view():
        return 2

    instance = DagsterInstance.ephemeral()
    all_assets = [regional_table, other_regional_table, union_relations_view]
    materialize(
        assets=all_assets,
        instance=instance,
        selection=[regional_table, union_relations_view],
    )
    result = evaluate_automation_conditions(
        defs=Definitions(assets=all_assets), instance=instance
    )
    assert result.total_requested == 0

    regional_table_v2 = _deploy("regional_table", "2", _TABLE_TAG)
    assets_v2 = [regional_table_v2, other_regional_table, union_relations_view]
    defs_v2 = Definitions(assets=assets_v2)
    wrapper = AssetKey("union_relations_view")

    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(wrapper) == 0

    # Parent lands while the gate holds the wrapper
    materialize(assets=assets_v2, instance=instance, selection=[regional_table_v2])
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(wrapper) == 0

    # Stale wrapper run finishes
    materialize(assets=assets_v2, instance=instance, selection=[union_relations_view])
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(wrapper) == 0

    # Gate opens: the trigger is still armed
    materialize(assets=assets_v2, instance=instance, selection=[other_regional_table])
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(wrapper) == 1


def test_union_relations_view_fires_per_parent_landing():
    """Two parents change code in one deploy (e.g. Newark and Camden). Each
    landing can change the column set, so the wrapper fires once per landing.
    """

    @asset(tags=_TABLE_TAG, code_version="1")
    def newark_table():
        return 1

    @asset(tags=_TABLE_TAG, code_version="1")
    def camden_table():
        return 1

    @asset(
        deps=[newark_table, camden_table],
        automation_condition=_get_union_relations_condition(),
        tags=_VIEW_TAG,
    )
    def union_relations_view():
        return 2

    instance = DagsterInstance.ephemeral()
    all_assets = [newark_table, camden_table, union_relations_view]
    materialize(assets=all_assets, instance=instance)
    result = evaluate_automation_conditions(
        defs=Definitions(assets=all_assets), instance=instance
    )
    assert result.total_requested == 0

    newark_v2 = _deploy("newark_table", "2", _TABLE_TAG)
    camden_v2 = _deploy("camden_table", "2", _TABLE_TAG)
    assets_v2 = [newark_v2, camden_v2, union_relations_view]
    defs_v2 = Definitions(assets=assets_v2)
    wrapper = AssetKey("union_relations_view")

    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(wrapper) == 0

    materialize(assets=assets_v2, instance=instance, selection=[newark_v2])
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(wrapper) == 1

    # Pretend the requested run completed
    materialize(assets=assets_v2, instance=instance, selection=[union_relations_view])
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(wrapper) == 0

    materialize(assets=assets_v2, instance=instance, selection=[camden_v2])
    result = evaluate_automation_conditions(
        defs=defs_v2, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(wrapper) == 1


def test_union_relations_condition_change_does_not_fire_all():
    """Shipping the new condition changes the condition tree, so its new nodes
    have no cursor. newly_true() treats a missing cursor as "everything newly
    true"; the first evaluation must still request nothing when no parent
    updated.
    """

    @asset(tags=_TABLE_TAG, code_version="1")
    def regional_table():
        return 1

    @asset(
        key="union_relations_view",
        deps=[regional_table],
        automation_condition=_get_view_condition(),
        tags=_VIEW_TAG,
    )
    def wrapper_old_condition():
        return 2

    @asset(
        key="union_relations_view",
        deps=[regional_table],
        automation_condition=_get_union_relations_condition(),
        tags=_VIEW_TAG,
    )
    def wrapper_new_condition():
        return 2

    instance = DagsterInstance.ephemeral()
    materialize(assets=[regional_table, wrapper_old_condition], instance=instance)
    result = evaluate_automation_conditions(
        defs=Definitions(assets=[regional_table, wrapper_old_condition]),
        instance=instance,
    )
    assert result.total_requested == 0

    result = evaluate_automation_conditions(
        defs=Definitions(assets=[regional_table, wrapper_new_condition]),
        instance=instance,
        cursor=result.cursor,
    )
    assert result.get_num_requested(AssetKey("union_relations_view")) == 0


def test_cron_table_not_requested_on_upstream_update():
    """Cron tables ignore upstream data updates; only the tick triggers.

    This is the whole point of the condition: an expensive table whose
    consumers refresh nightly should not rebuild on every upstream refresh.
    """

    @asset(tags=_TABLE_TAG)
    def upstream_table():
        return 1

    @asset(
        deps=[upstream_table],
        automation_condition=dbt_cron_automation_condition(
            "0 0 * * *", cron_timezone="UTC"
        ),
        tags=_TABLE_TAG,
    )
    def cron_table():
        return 2

    instance = DagsterInstance.ephemeral()
    all_assets = [upstream_table, cron_table]
    defs = Definitions(assets=all_assets)

    materialize(assets=all_assets, instance=instance)

    t0 = datetime(2026, 1, 1, 6, 0, tzinfo=UTC)
    result = evaluate_automation_conditions(
        defs=defs, instance=instance, evaluation_time=t0
    )
    assert result.total_requested == 0

    # upstream data refresh mid-day: eager tables would rebuild; cron must not
    materialize(assets=[upstream_table], instance=instance, selection=[upstream_table])

    result = evaluate_automation_conditions(
        defs=defs,
        instance=instance,
        cursor=result.cursor,
        evaluation_time=datetime(2026, 1, 1, 12, 0, tzinfo=UTC),
    )
    assert result.get_num_requested(AssetKey("cron_table")) == 0

    # midnight tick crossed: requested exactly once
    result = evaluate_automation_conditions(
        defs=defs,
        instance=instance,
        cursor=result.cursor,
        evaluation_time=datetime(2026, 1, 2, 0, 1, tzinfo=UTC),
    )
    assert result.get_num_requested(AssetKey("cron_table")) == 1

    # trigger consumed by the request: not re-requested before the next tick
    result = evaluate_automation_conditions(
        defs=defs,
        instance=instance,
        cursor=result.cursor,
        evaluation_time=datetime(2026, 1, 2, 0, 2, tzinfo=UTC),
    )
    assert result.get_num_requested(AssetKey("cron_table")) == 0


def test_cron_table_requested_on_code_version_change():
    """Deploys still rebuild cron tables immediately, without waiting for
    the next tick — code_version_changed is retained from the shared
    condition skeleton."""

    @asset(tags=_TABLE_TAG, code_version="1")
    def versioned_cron_table():
        return 1

    versioned_cron_table = versioned_cron_table.map_asset_specs(
        lambda spec: spec.replace_attributes(
            automation_condition=dbt_cron_automation_condition(
                "0 0 * * *", cron_timezone="UTC"
            )
        )
    )

    instance = DagsterInstance.ephemeral()
    defs = Definitions(assets=[versioned_cron_table])

    materialize(assets=[versioned_cron_table], instance=instance)

    t0 = datetime(2026, 1, 1, 6, 0, tzinfo=UTC)
    result = evaluate_automation_conditions(
        defs=defs, instance=instance, evaluation_time=t0
    )
    assert result.total_requested == 0

    # simulate deploy: code version changes, no cron tick crossed
    @asset(key="versioned_cron_table", tags=_TABLE_TAG, code_version="2")
    def versioned_cron_table_v2():
        return 1

    versioned_cron_table_v2 = versioned_cron_table_v2.map_asset_specs(
        lambda spec: spec.replace_attributes(
            automation_condition=dbt_cron_automation_condition(
                "0 0 * * *", cron_timezone="UTC"
            )
        )
    )

    defs_v2 = Definitions(assets=[versioned_cron_table_v2])
    result = evaluate_automation_conditions(
        defs=defs_v2,
        instance=instance,
        cursor=result.cursor,
        evaluation_time=datetime(2026, 1, 1, 6, 5, tzinfo=UTC),
    )
    assert result.get_num_requested(AssetKey("versioned_cron_table")) == 1


def test_translator_meta_cron_schedule_override():
    """meta.dagster.automation_condition.cron_schedule overrides the
    materialized-type condition; absent meta falls through unchanged."""
    from teamster.libraries.dbt.dagster_dbt_translator import (
        CustomDagsterDbtTranslator,
    )

    translator = CustomDagsterDbtTranslator(
        code_location="kipptaf", local_timezone="America/New_York"
    )

    # no cron_timezone in meta: the translator's local_timezone applies
    cron_props = {
        "config": {
            "materialized": "table",
            "meta": {
                "dagster": {"automation_condition": {"cron_schedule": "0 0 * * *"}}
            },
        }
    }
    assert translator.get_automation_condition(
        cron_props
    ) == dbt_cron_automation_condition("0 0 * * *", cron_timezone="America/New_York")

    # explicit meta cron_timezone wins over the translator's local_timezone
    tz_props = {
        "config": {
            "materialized": "table",
            "meta": {
                "dagster": {
                    "automation_condition": {
                        "cron_schedule": "0 0 * * *",
                        "cron_timezone": "UTC",
                    }
                }
            },
        }
    }
    assert translator.get_automation_condition(
        tz_props
    ) == dbt_cron_automation_condition("0 0 * * *", cron_timezone="UTC")

    plain_table_props = {"config": {"materialized": "table", "meta": {}}}
    assert (
        translator.get_automation_condition(plain_table_props)
        == dbt_table_automation_condition()
    )

    plain_view_props = {"config": {"materialized": "view", "meta": {}}}
    assert (
        translator.get_automation_condition(plain_view_props)
        == dbt_view_automation_condition()
    )

    # top-level meta (no config.meta) is the fallback arm of _get_dbt_meta
    top_level_meta_props = {
        "config": {"materialized": "table"},
        "meta": {"dagster": {"automation_condition": {"cron_schedule": "0 0 * * *"}}},
    }
    assert translator.get_automation_condition(
        top_level_meta_props
    ) == dbt_cron_automation_condition("0 0 * * *", cron_timezone="America/New_York")

    # the override is table-only: a view carrying the meta key keeps its
    # view condition (union_relations detection must not be lost)
    view_with_cron_props = {
        "config": {
            "materialized": "view",
            "meta": {
                "dagster": {"automation_condition": {"cron_schedule": "0 0 * * *"}}
            },
        }
    }
    assert (
        translator.get_automation_condition(view_with_cron_props)
        == dbt_view_automation_condition()
    )

    # an empty cron_schedule fails the truthiness guard and falls through
    empty_cron_props = {
        "config": {
            "materialized": "table",
            "meta": {"dagster": {"automation_condition": {"cron_schedule": ""}}},
        }
    }
    assert (
        translator.get_automation_condition(empty_cron_props)
        == dbt_table_automation_condition()
    )


def test_translator_meta_block_on_failed_deps():
    """meta.dagster.automation_condition.block_on_failed_deps wraps the table
    or cron condition in the failed-deps guard; views ignore it."""
    from teamster.libraries.dbt.dagster_dbt_translator import (
        CustomDagsterDbtTranslator,
    )

    translator = CustomDagsterDbtTranslator(
        code_location="kipptaf", local_timezone="America/New_York"
    )

    def props(materialized: str, **condition_meta) -> dict:
        return {
            "config": {
                "materialized": materialized,
                "meta": {"dagster": {"automation_condition": condition_meta}},
            }
        }

    assert translator.get_automation_condition(
        props("table", block_on_failed_deps=True)
    ) == with_failed_deps_guard(dbt_table_automation_condition())

    assert translator.get_automation_condition(
        props("table", block_on_failed_deps=True, cron_schedule="0 0 * * *")
    ) == with_failed_deps_guard(
        dbt_cron_automation_condition("0 0 * * *", cron_timezone="America/New_York")
    )

    assert (
        translator.get_automation_condition(props("view", block_on_failed_deps=True))
        == dbt_view_automation_condition()
    )

    assert (
        translator.get_automation_condition(props("table", block_on_failed_deps=False))
        == dbt_table_automation_condition()
    )


def test_translator_meta_allow_missing_deps():
    """meta.dagster.automation_condition.allow_missing_deps drops the
    missing-deps guard from the table or cron condition; views ignore it."""
    from teamster.libraries.dbt.dagster_dbt_translator import (
        CustomDagsterDbtTranslator,
    )

    translator = CustomDagsterDbtTranslator(
        code_location="kippcamden", local_timezone="America/New_York"
    )

    def props(materialized: str, **condition_meta) -> dict:
        return {
            "config": {
                "materialized": materialized,
                "meta": {"dagster": {"automation_condition": condition_meta}},
            }
        }

    assert translator.get_automation_condition(
        props("table", allow_missing_deps=True)
    ) == dbt_table_automation_condition(allow_missing_deps=True)
    assert (
        dbt_table_automation_condition(allow_missing_deps=True)
        != dbt_table_automation_condition()
    )

    assert translator.get_automation_condition(
        props("table", allow_missing_deps=True, cron_schedule="0 0 * * *")
    ) == dbt_cron_automation_condition(
        "0 0 * * *", cron_timezone="America/New_York", allow_missing_deps=True
    )

    assert (
        translator.get_automation_condition(props("view", allow_missing_deps=True))
        == dbt_view_automation_condition()
    )


def test_cron_table_tick_latched_while_dep_missing():
    """A tick that fires while a dep is missing is not lost: the
    .since(newly_requested | newly_updated) wrapper latches the trigger and
    the request goes out once the dep guard clears — no new tick needed.

    This is the deps-guard behavior the docstring advertises, and what the
    same-tick run batching of response_rollup -> assessment star relies on.
    """

    @asset(tags=_TABLE_TAG)
    def latch_upstream():
        return 1

    @asset(
        deps=[latch_upstream],
        automation_condition=dbt_cron_automation_condition(
            "0 0 * * *", cron_timezone="UTC"
        ),
        tags=_TABLE_TAG,
    )
    def latch_cron_table():
        return 2

    instance = DagsterInstance.ephemeral()
    defs = Definitions(assets=[latch_upstream, latch_cron_table])

    # only the cron table exists; its dep is missing
    materialize(
        assets=[latch_upstream, latch_cron_table],
        instance=instance,
        selection=[latch_cron_table],
    )

    result = evaluate_automation_conditions(
        defs=defs,
        instance=instance,
        evaluation_time=datetime(2026, 1, 1, 6, 0, tzinfo=UTC),
    )
    assert result.total_requested == 0

    # tick crosses midnight while the dep is still missing: blocked
    result = evaluate_automation_conditions(
        defs=defs,
        instance=instance,
        cursor=result.cursor,
        evaluation_time=datetime(2026, 1, 2, 0, 1, tzinfo=UTC),
    )
    assert result.get_num_requested(AssetKey("latch_cron_table")) == 0

    # dep materializes — no new tick — and the latched trigger fires
    materialize(assets=[latch_upstream], instance=instance, selection=[latch_upstream])
    result = evaluate_automation_conditions(
        defs=defs,
        instance=instance,
        cursor=result.cursor,
        evaluation_time=datetime(2026, 1, 2, 0, 10, tzinfo=UTC),
    )
    assert result.get_num_requested(AssetKey("latch_cron_table")) == 1


def test_table_dep_update_during_own_run_triggers_follow_up():
    """A dep update that lands while the table's own run is in flight must
    trigger one more run, not be cleared by that run's completion (#5822).

    The stale run read the old dep. Its materialization and the dep update
    land in the same tick window, so a newly_updated reset would win.
    """

    @asset(tags=_TABLE_TAG)
    def midrun_dep():
        return 1

    @asset(
        deps=[midrun_dep],
        automation_condition=_get_table_condition(),
        tags=_TABLE_TAG,
    )
    def midrun_table():
        return 2

    instance = DagsterInstance.ephemeral()
    all_assets = [midrun_dep, midrun_table]
    defs = Definitions(assets=all_assets)
    table = AssetKey("midrun_table")

    materialize(assets=all_assets, instance=instance)
    result = evaluate_automation_conditions(defs=defs, instance=instance)

    materialize(assets=all_assets, instance=instance, selection=[midrun_dep])
    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(table) == 1

    # run is in flight; nothing new lands this tick
    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(table) == 0

    # dep lands mid-run, then the stale run finishes, in one tick window
    materialize(assets=all_assets, instance=instance, selection=[midrun_dep])
    materialize(assets=all_assets, instance=instance, selection=[midrun_table])
    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(table) == 1

    # exactly one follow-up
    materialize(assets=all_assets, instance=instance, selection=[midrun_table])
    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(table) == 0


def test_table_two_feed_race_triggers_follow_up():
    """kippmiami int_finalsite__enrollment_lifecycle joins two feeds that
    rebuild in separate concurrent runs (#4834). A run triggered by one feed
    must not swallow the other feed's update when it lands in the same tick
    the run finishes, even after the run's materialization.
    """

    @asset(tags=_TABLE_TAG)
    def contacts_feed():
        return 1

    @asset(tags=_TABLE_TAG)
    def status_report_feed():
        return 1

    @asset(
        deps=[contacts_feed, status_report_feed],
        automation_condition=_get_table_condition(),
        tags=_TABLE_TAG,
    )
    def two_feed_table():
        return 2

    instance = DagsterInstance.ephemeral()
    all_assets = [contacts_feed, status_report_feed, two_feed_table]
    defs = Definitions(assets=all_assets)
    table = AssetKey("two_feed_table")

    materialize(assets=all_assets, instance=instance)
    result = evaluate_automation_conditions(defs=defs, instance=instance)

    materialize(assets=all_assets, instance=instance, selection=[contacts_feed])
    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(table) == 1

    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(table) == 0

    # run finishes on the old status report, then the new one lands, one tick
    materialize(assets=all_assets, instance=instance, selection=[two_feed_table])
    materialize(assets=all_assets, instance=instance, selection=[status_report_feed])
    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(table) == 1

    # exactly one follow-up
    materialize(assets=all_assets, instance=instance, selection=[two_feed_table])
    result = evaluate_automation_conditions(
        defs=defs, instance=instance, cursor=result.cursor
    )
    assert result.get_num_requested(table) == 0


def test_table_not_rerun_after_dep_updated_in_same_run():
    """A dep updated by the same run as the table must not re-trigger it:
    any_deps_updated drops updates from runs that targeted this asset.
    """

    @asset(tags=_TABLE_TAG)
    def same_run_dep():
        return 1

    @asset(
        deps=[same_run_dep],
        automation_condition=_get_table_condition(),
        tags=_TABLE_TAG,
    )
    def same_run_table():
        return 2

    instance = DagsterInstance.ephemeral()
    all_assets = [same_run_dep, same_run_table]
    defs = Definitions(assets=all_assets)
    table = AssetKey("same_run_table")

    materialize(assets=all_assets, instance=instance)
    result = evaluate_automation_conditions(defs=defs, instance=instance)

    # materialize() records an empty run asset_selection, which
    # executed_with_root_target reads; a job run records it, as sensor runs do
    defs.resolve_implicit_global_asset_job_def().execute_in_process(
        instance=instance, asset_selection=[AssetKey("same_run_dep"), table]
    )
    for _ in range(2):
        result = evaluate_automation_conditions(
            defs=defs, instance=instance, cursor=result.cursor
        )
        assert result.get_num_requested(table) == 0


def test_cron_table_tick_during_own_run_triggers_follow_up():
    """A cron tick that passes while the table's own run is in flight must
    not be cleared by that run's completion (#5822).
    """

    @asset(tags=_TABLE_TAG)
    def midrun_cron_dep():
        return 1

    @asset(
        deps=[midrun_cron_dep],
        automation_condition=dbt_cron_automation_condition(
            "0 0 * * *", cron_timezone="UTC"
        ),
        tags=_TABLE_TAG,
    )
    def midrun_cron_table():
        return 2

    instance = DagsterInstance.ephemeral()
    all_assets = [midrun_cron_dep, midrun_cron_table]
    defs = Definitions(assets=all_assets)
    table = AssetKey("midrun_cron_table")

    materialize(assets=all_assets, instance=instance)
    result = evaluate_automation_conditions(
        defs=defs,
        instance=instance,
        evaluation_time=datetime(2026, 1, 1, 23, 0, tzinfo=UTC),
    )

    result = evaluate_automation_conditions(
        defs=defs,
        instance=instance,
        cursor=result.cursor,
        evaluation_time=datetime(2026, 1, 2, 0, 1, tzinfo=UTC),
    )
    assert result.get_num_requested(table) == 1

    result = evaluate_automation_conditions(
        defs=defs,
        instance=instance,
        cursor=result.cursor,
        evaluation_time=datetime(2026, 1, 2, 0, 2, tzinfo=UTC),
    )
    assert result.get_num_requested(table) == 0

    # the run spans the next tick and finishes in the same tick window
    materialize(assets=all_assets, instance=instance, selection=[midrun_cron_table])
    result = evaluate_automation_conditions(
        defs=defs,
        instance=instance,
        cursor=result.cursor,
        evaluation_time=datetime(2026, 1, 3, 0, 1, tzinfo=UTC),
    )
    assert result.get_num_requested(table) == 1
