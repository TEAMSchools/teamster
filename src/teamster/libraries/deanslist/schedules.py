from itertools import groupby
from operator import itemgetter

from dagster import (
    AssetsDefinition,
    MultiPartitionKey,
    MultiPartitionsDefinition,
    RunRequest,
    ScheduleEvaluationContext,
    StaticPartitionsDefinition,
    define_asset_job,
    in_process_executor,
    multiprocess_executor,
    schedule,
)
from dagster_shared import check
from dateutil.relativedelta import relativedelta

from teamster.core.utils.classes import FiscalYear


def build_deanslist_job_schedule(
    schedule_name: str,
    cron_schedule: str,
    execution_timezone: str,
    asset_selection: list[AssetsDefinition],
    current_fiscal_year: FiscalYear | None = None,
    lookback_months: int = 0,
    job_name: str | None = None,
):
    # One pod per run instead of one per asset: GKE preempts pods on nodes it
    # adds during the midnight burst (#6225). Multi-asset runs keep their steps
    # parallel inside the run pod. Each step's child process re-imports the code
    # location, so every multiprocess run (more than 1 asset) outgrows the
    # default run pod memory.
    job = define_asset_job(
        name=job_name or schedule_name.removesuffix("_schedule"),
        selection=asset_selection,
        tags=(
            {
                "dagster-k8s/config": {
                    "container_config": {
                        "resources": {
                            "requests": {"memory": "3.5Gi"},
                            "limits": {"memory": "4.0Gi"},
                        }
                    }
                }
            }
            if len(asset_selection) > 1
            else None
        ),
        executor_def=(
            in_process_executor
            if len(asset_selection) == 1
            else multiprocess_executor.configured(
                {"max_concurrent": len(asset_selection)}
            )
        ),
    )

    @schedule(
        name=schedule_name,
        cron_schedule=cron_schedule,
        execution_timezone=execution_timezone,
        target=job,
    )
    def _schedule(context: ScheduleEvaluationContext):
        run_request_kwargs = []

        for asset in asset_selection:
            if isinstance(asset.partitions_def, StaticPartitionsDefinition):
                partitions_def_identifier = (
                    asset.partitions_def.get_serializable_unique_identifier()
                )

                for partition_key in asset.partitions_def.get_partition_keys():
                    run_request_kwargs.append(
                        {
                            "key": asset.key,
                            "partitions_def": partitions_def_identifier,
                            "partition_key": partition_key,
                        }
                    )
            elif isinstance(asset.partitions_def, MultiPartitionsDefinition):
                # the prior year's June partition requests that whole fiscal year
                # filtered by UpdatedSince, so keeping it scheduled catches late
                # edits to prior-year records
                cutoff_fmt = (
                    check.not_none(value=current_fiscal_year).start
                    - relativedelta(months=lookback_months)
                ).isoformat()

                partitions_def_identifier = (
                    asset.partitions_def.get_serializable_unique_identifier()
                )
                school_partition_keys = (
                    asset.partitions_def.get_partitions_def_for_dimension("school")
                ).get_partition_keys()
                date_partition_keys = (
                    asset.partitions_def.get_partitions_def_for_dimension("date")
                ).get_partition_keys()

                for school in school_partition_keys:
                    for date in date_partition_keys:
                        if date >= cutoff_fmt:
                            run_request_kwargs.append(
                                {
                                    "key": asset.key,
                                    "partitions_def": partitions_def_identifier,
                                    "partition_key": MultiPartitionKey(
                                        {"school": school, "date": date}
                                    ),
                                }
                            )

        item_getter = itemgetter("partitions_def", "partition_key")

        for (partitions_def, partition_key), group in groupby(
            iterable=sorted(run_request_kwargs, key=item_getter), key=item_getter
        ):
            yield RunRequest(
                run_key=f"deanslist_{partitions_def}_{partition_key}",
                asset_selection=[g["key"] for g in group],
                partition_key=partition_key,
            )

    return _schedule
