import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from dagster import (
    AssetsDefinition,
    RunRequest,
    SensorEvaluationContext,
    SensorResult,
    SkipReason,
    sensor,
)
from dagster_shared import check

from teamster.libraries.ssh.resources import SSHResource


def build_edplan_sftp_sensor(
    assets: list[AssetsDefinition],
    code_location: str,
    execution_timezone: ZoneInfo,
    minimum_interval_seconds=None,
):
    # asset_selection runs on the implicit asset job, which accepts assets with
    # different partitions definitions; the name keeps the existing cursor.
    @sensor(
        name=f"{code_location}_edplan_sftp_asset_job_sensor",
        asset_selection=assets,
        minimum_interval_seconds=minimum_interval_seconds,
    )
    def _sensor(context: SensorEvaluationContext, ssh_edplan: SSHResource):
        now_timestamp = datetime.now(execution_timezone).timestamp()

        run_requests = []
        cursor: dict = json.loads(context.cursor or "{}")

        files = ssh_edplan.listdir_attr_r_or_skip(remote_dir="Reports")

        if isinstance(files, SkipReason):
            return files

        for asset in assets:
            asset_identifier = asset.key.to_python_identifier()
            context.log.info(asset_identifier)

            last_run = cursor.get(asset_identifier, 0)
            # Cursor on file mtime, not tick time: a file written during a tick
            # has an mtime below the tick's start and would be skipped forever.
            max_mtime = last_run

            for f, _ in files:
                match = re.match(
                    pattern=asset.metadata_by_key[asset.key]["remote_file_regex"],
                    string=f.filename,
                )

                if (
                    match is not None
                    and f.st_mtime > last_run
                    and check.not_none(value=f.st_size) > 0
                ):
                    context.log.info(f"{f.filename}: {f.st_mtime} - {f.st_size}")
                    # Daily partitions are in execution_timezone; a UTC date runs a
                    # day ahead in the evening and names a partition not yet
                    # created.
                    partition_key = (
                        datetime.fromtimestamp(
                            timestamp=check.not_none(value=f.st_mtime),
                            tz=execution_timezone,
                        )
                        .date()
                        .isoformat()
                    )

                    run_requests.append(
                        RunRequest(
                            run_key=(
                                f"{asset_identifier}_{partition_key}_{now_timestamp}"
                            ),
                            partition_key=(
                                partition_key if asset.partitions_def else None
                            ),
                            asset_selection=[asset.key],
                        )
                    )
                    max_mtime = max(max_mtime, check.not_none(value=f.st_mtime))

            if max_mtime > last_run:
                cursor[asset_identifier] = max_mtime

        return SensorResult(run_requests=run_requests, cursor=json.dumps(obj=cursor))

    return _sensor
