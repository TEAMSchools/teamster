import json
import re
from collections.abc import Mapping

from dagster import (
    AssetCheckResult,
    AssetExecutionContext,
    AssetObservation,
    RetryPolicy,
)
from dagster_dbt import DagsterDbtTranslator, DbtCliResource, DbtProject, dbt_assets
from dagster_shared import check

# imported for its side effect: caches dagster-dbt's dbt v2 selections
import teamster.libraries.dbt.selection_cache  # noqa: F401

# The BigQuery error reasons dbt's own engine treats as transient. dbt v2 names
# the reason in a failed node's run_results message (`googleapi: Error 500:
# ..., backendError (Query: ...)`); dbt 1.x messages carry no reason, so this
# never matches.
# shortcut: drop once a dbt v2 release retries these itself (dbt-labs/dbt#16309).
TRANSIENT_BIGQUERY_ERROR = re.compile(
    r"\b(?:backendError|internalError|rateLimitExceeded"
    r"|jobBackendError|jobInternalError|jobRateLimitExceeded)\b"
)

# dagster-dbt passes --select to dbt as one argv string, and Linux caps one
# argument at 128 KiB (MAX_ARG_STRLEN). Past this, fail as before the retry.
MAX_RETRY_SELECTION_BYTES = 120_000


def get_transient_retry_selection(run_results: dict, manifest: Mapping) -> str | None:
    """Return the nodes to rebuild when every dbt build error is transient.

    Args:
        run_results: The build's `run_results.json`.
        manifest: The dbt manifest the build ran against.

    Returns:
        A --select value naming the errored nodes and the nodes dbt skipped
        because of them by dot-joined fqn, or None when there is no error, any
        error is not a transient BigQuery failure, any test failed, or the
        value is empty or longer than MAX_RETRY_SELECTION_BYTES.
    """
    results = run_results["results"]
    errors = [r for r in results if r["status"] == "error"]

    # a failed test also skips its dependents; rebuilding them would bypass it
    if (
        not errors
        or any(r["status"] == "fail" for r in results)
        or not all(TRANSIENT_BIGQUERY_ERROR.search(r["message"] or "") for r in errors)
    ):
        return None

    selection = " ".join(
        ".".join(manifest["nodes"][r["unique_id"]]["fqn"])
        for r in results
        # unit tests live under manifest["unit_tests"]; the model's rebuild
        # selects them again
        if r["status"] in ("error", "skipped") and r["unique_id"] in manifest["nodes"]
    )

    # an empty --select would build the whole project
    if not selection or len(selection.encode()) > MAX_RETRY_SELECTION_BYTES:
        return None

    return selection


def build_dbt_assets(
    manifest,
    dagster_dbt_translator: DagsterDbtTranslator,
    select: str = "fqn:*",
    exclude: str | None = None,
    selector: str | None = None,
    partitions_def=None,
    name: str | None = None,
    op_tags: dict[str, object] | None = None,
    retry_policy: RetryPolicy | None = None,
    project: DbtProject | None = None,
):
    sources = manifest["sources"]

    # dagster-dbt selects against a dict shim of the manifest, which lacks dbt's
    # depends_on_nodes property; a cautious criterion in selectors.yml reads it.
    # shortcut: patches the dict in place; drop when dagster-dbt adds the key.
    for node in manifest["nodes"].values():
        node.setdefault("depends_on_nodes", node["depends_on"].get("nodes", []))

    @dbt_assets(
        manifest=manifest,
        select=select,
        exclude=exclude,
        selector=selector,
        name=name,
        partitions_def=partitions_def,
        dagster_dbt_translator=dagster_dbt_translator,
        op_tags=op_tags,
        retry_policy=retry_policy,
        project=project,
    )
    def _assets(context: AssetExecutionContext, dbt_cli: DbtCliResource):
        # TEMP profiling: revert before merge
        from teamster.libraries.dbt import selection_cache as _sc

        context.log.info(
            "PROFILE step: "
            + " | ".join(
                [*_sc.PROFILE, f"step body at process age {_sc.process_age():.1f}s"]
            )
        )

        # get upstream nodes for asset selection
        selection_depends_on_nodes = [
            node
            for node_props in manifest["nodes"].values()
            # seeds carry depends_on.macros only, no depends_on.nodes
            for node in node_props["depends_on"].get("nodes", [])
            if dagster_dbt_translator.get_asset_key(node_props)
            in context.selected_asset_keys
        ]

        # filter upstream nodes for external sources
        external_sources = [
            sources[node]
            for node in selection_depends_on_nodes
            if sources.get(node, {}).get("external")
        ]

        if external_sources:
            # stage external sources
            select: str = " ".join(
                {f"{s['source_name']}.{s['name']}" for s in external_sources}
            )

            stage_external_sources = dbt_cli.cli(
                args=[
                    "run-operation",
                    "stage_external_sources",
                    "--args",
                    json.dumps({"select": select}),
                    "--vars",
                    json.dumps({"ext_full_refresh": "true"}),
                ],
                manifest=manifest,
                dagster_dbt_translator=dagster_dbt_translator,
            )

            for event in stage_external_sources.stream_raw_events():
                context.log.info(msg=event)

            # refresh_external_metadata_cache for biglake tables
            relation_names: list[str] = list(
                {
                    s["relation_name"]
                    for s in external_sources
                    if s["external"]["options"].get("connection_name") is not None
                }
            )

            if relation_names:
                refresh_external_metadata_cache = dbt_cli.cli(
                    args=[
                        "run-operation",
                        "refresh_external_metadata_cache",
                        "--args",
                        json.dumps({"relation_names": relation_names}),
                    ],
                    manifest=manifest,
                    dagster_dbt_translator=dagster_dbt_translator,
                    raise_on_error=False,
                )

                for event in refresh_external_metadata_cache.stream_raw_events():
                    context.log.info(msg=event)

                if error := refresh_external_metadata_cache.get_error():
                    error_str = str(error)
                    tolerated_patterns = [
                        # Concurrent refresh on the same table — harmless.
                        r"Another metadata cache refresh job with id [\w-]+ is ongoing for table",
                        # New source's first deploy: relation_name in the manifest
                        # reflects the deploy-time target's schema (typically prod),
                        # but stage_external_sources just created the table under the
                        # runtime target's schema. The just-created table's metadata
                        # cache is fresh by construction, so the refresh is redundant.
                        r"Not found: Table \S+ was not found in location",
                    ]
                    if any(re.search(p, error_str) for p in tolerated_patterns):
                        context.log.warning(msg=error_str)
                    else:
                        raise error

        # dagster-dbt emits AssetObservation only for a test it cannot report as
        # a selected check: one pulled in by dbt's eager indirect selection, or
        # a multi-parent singular test with no meta.dagster.ref. It lands on
        # every parent and pushes real materializations out of the asset
        # catalog. The test result stays in the dbt logs. Recheck
        # _to_observation_events_for_test on a dagster-dbt upgrade. A check
        # already reported is not reported again by the retry.
        reported_checks = set()

        def _keep(event) -> bool:
            if isinstance(event, AssetObservation):
                return False
            if isinstance(event, AssetCheckResult):
                check_key = (event.asset_key, event.check_name)
                if check_key in reported_checks:
                    return False
                reported_checks.add(check_key)
            return True

        # A test that errored may pass on the rebuild: hold its result so the
        # check reports the rebuild's outcome, not a transient error.
        held_checks: list[AssetCheckResult] = []

        # build models
        dbt_build = dbt_cli.cli(
            args=["build", "--otel-file-name", "otel.jsonl"],  # TEMP profiling
            context=context,
            raise_on_error=False,
        )

        # column schema comes from the dagster package's post-hook in each project
        for event in dbt_build.stream():
            if (
                isinstance(event, AssetCheckResult)
                and event.metadata["status"].value == "error"
            ):
                held_checks.append(event)
            elif _keep(event):
                yield event

        # TEMP profiling: revert before merge
        try:
            spans = [
                s
                for line in (dbt_build.target_path / "otel.jsonl").open()
                if (s := json.loads(line)).get("record_type") == "SpanEnd"
            ]
            roots = {s["span_id"] for s in spans if s["parent_span_id"] is None}
            phases = sorted(
                (
                    (int(s["end_time_unix_nano"]) - int(s["start_time_unix_nano"]))
                    / 1e9,
                    s["span_name"],
                )
                for s in spans
                if s["parent_span_id"] is None or s["parent_span_id"] in roots
            )[::-1][:12]
            context.log.info(
                "PROFILE dbt: " + " | ".join(f"{t:.2f}s {n}" for t, n in phases)
            )
        except Exception as e:  # noqa: BLE001
            context.log.warning(f"PROFILE dbt failed: {e!r}")

        if dbt_build.is_successful():
            yield from held_checks
            return

        retry_selection = get_transient_retry_selection(
            run_results=dbt_build.get_artifact("run_results.json"),
            manifest=dbt_build.manifest,
        )

        if retry_selection is None:
            yield from (e for e in held_checks if _keep(e))
            raise check.not_none(dbt_build.get_error())

        context.log.warning(
            msg=(
                "Rebuilding after transient BigQuery errors: "
                f"{len(retry_selection.split())} nodes"
            )
        )

        # Without context: dagster-dbt would union --select with the whole
        # step's selection. Every name here was in the step's selection, so
        # converting the events with context below stays within its outputs.
        # `empty` keeps eager selection from adding tests the step never ran.
        dbt_retry = dbt_cli.cli(
            args=[
                "build",
                "--select",
                retry_selection,
                "--indirect-selection",
                "empty",
            ],
            manifest=dbt_build.manifest,
            dagster_dbt_translator=dbt_build.dagster_dbt_translator,
            raise_on_error=False,
        )

        for raw_event in dbt_retry.stream_raw_events():
            for event in raw_event.to_default_asset_events(
                manifest=dbt_retry.manifest,
                dagster_dbt_translator=dbt_retry.dagster_dbt_translator,
                context=context,
                target_path=dbt_retry.target_path,
            ):
                if _keep(event):
                    yield event

        # a held check the rebuild did not re-run keeps its first result
        yield from (e for e in held_checks if _keep(e))

        if error := dbt_retry.get_error():
            raise error

    return _assets
