import json
from datetime import datetime, timezone

from dagster import (
    AddDynamicPartitionsRequest,
    RunRequest,
    SensorEvaluationContext,
    SensorResult,
    define_asset_job,
    in_process_executor,
    sensor,
)
from dagster_shared import check
from googleapiclient.errors import HttpError

from teamster.code_locations.kipptaf.google.forms.assets import (
    GOOGLE_FORMS_PARTITIONS_DEF,
    responses,
)
from teamster.libraries.google.drive.resources import GoogleDriveResource
from teamster.libraries.google.forms.resources import GoogleFormsResource

# In process: a step pod per form adds to the pod bursts that GKE preempts on
# new nodes (#6225). Each form is still its own run.
google_forms_responses_asset_job = define_asset_job(
    # trunk-ignore(pyright/reportFunctionMemberAccess)
    name=f"{responses.key.to_python_identifier()}_asset_job",
    # trunk-ignore(pyright/reportArgumentType)
    selection=[responses],
    executor_def=in_process_executor,
)


@sensor(
    # trunk-ignore(pyright/reportFunctionMemberAccess)
    name=f"{responses.key.to_python_identifier()}_sensor",
    target=google_forms_responses_asset_job,
    minimum_interval_seconds=(15 * 60),
)
def google_forms_responses_sensor(
    context: SensorEvaluationContext,
    google_drive: GoogleDriveResource,
    google_forms: GoogleFormsResource,
):
    now = datetime.now(timezone.utc)
    run_requests = []
    cursor: dict = json.loads(context.cursor or "{}")

    # get forms for partition
    forms = google_drive.files_list(
        corpora="drive",
        drive_id="0AKZ2G1Z8rxooUk9PVA",
        include_items_from_all_drives=True,
        q=(
            "mimeType='application/vnd.google-apps.form' and "
            "'1ZJAXcPfmdTDmJCqcMRje0czrwR7cF6hC' in parents"
        ),
        supports_all_drives=True,
    )

    for form_id in GOOGLE_FORMS_PARTITIONS_DEF.get_partition_keys(
        dynamic_partitions_store=context.instance
    ):
        timestamp = cursor.get(form_id, "1970-01-01T00:00:00Z")

        try:
            reponses = google_forms.list_responses(
                form_id=form_id, pageSize=1, filter=f"timestamp > {timestamp}"
            )
        except HttpError as e:
            # a deleted or unshared form must not fail the tick for every other
            # form; its cursor is kept, so it resumes if the form comes back
            if e.resp.status != 404:
                raise

            context.log.warning(msg=f"Form {form_id} not found; skipping")
            continue

        if reponses:
            context.log.info(msg=form_id)
            run_requests.append(
                RunRequest(
                    run_key=f"{context.sensor_name}__{form_id}__{now.timestamp()}",
                    partition_key=form_id,
                )
            )
            cursor[form_id] = now.isoformat().replace("+00:00", "Z")

    return SensorResult(
        run_requests=run_requests,
        cursor=json.dumps(obj=cursor),
        dynamic_partitions_requests=[
            AddDynamicPartitionsRequest(
                partitions_def_name=check.not_none(
                    value=GOOGLE_FORMS_PARTITIONS_DEF.name
                ),
                partition_keys=[f["id"] for f in forms],
            )
        ],
    )


sensors = [
    google_forms_responses_sensor,
]
