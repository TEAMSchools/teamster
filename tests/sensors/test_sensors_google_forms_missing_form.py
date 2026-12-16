"""Offline tests: a form that 404s is skipped without failing the tick."""

import json
from unittest.mock import MagicMock

import httplib2
import pytest
from dagster import DagsterInstance, SensorResult, build_sensor_context
from dagster_shared import check
from googleapiclient.errors import HttpError

from teamster.libraries.google.forms.resources import GoogleFormsResource

OLD_TIMESTAMP = "2025-01-09T17:52:11.213611Z"


def _http_error(status: int) -> HttpError:
    return HttpError(resp=httplib2.Response({"status": status}), content=b"")


class _StubDrive:
    def files_list(self, **kwargs) -> list:
        return []


class _StubForms:
    def __init__(self, errors: dict[str, HttpError]):
        self._errors = errors

    def list_responses(self, form_id: str, **kwargs) -> list:
        if form_id in self._errors:
            raise self._errors[form_id]

        return [{"responseId": "r1"}]


def _run_sensor(errors: dict[str, HttpError]) -> SensorResult:
    from teamster.code_locations.kipptaf.google.forms.assets import (
        GOOGLE_FORMS_PARTITIONS_DEF,
    )
    from teamster.code_locations.kipptaf.google.forms.sensors import (
        google_forms_responses_sensor,
    )

    instance = DagsterInstance.ephemeral()
    instance.add_dynamic_partitions(
        partitions_def_name=check.not_none(value=GOOGLE_FORMS_PARTITIONS_DEF.name),
        partition_keys=["form_gone", "form_ok"],
    )

    return check.inst(
        obj=google_forms_responses_sensor(
            context=build_sensor_context(
                instance=instance,
                sensor_name=google_forms_responses_sensor.name,
                cursor=json.dumps({"form_gone": OLD_TIMESTAMP}),
            ),
            google_forms=_StubForms(errors=errors),
            google_drive=_StubDrive(),
        ),
        ttype=SensorResult,
    )


def test_missing_form_is_skipped():
    result = _run_sensor(errors={"form_gone": _http_error(404)})

    assert [r.partition_key for r in check.not_none(result.run_requests)] == ["form_ok"]

    cursor = json.loads(check.not_none(value=result.cursor))

    # the skipped form keeps its old cursor, so it resumes if the form returns
    assert cursor["form_gone"] == OLD_TIMESTAMP
    assert "form_ok" in cursor


def test_other_http_errors_still_fail_the_tick():
    with pytest.raises(HttpError):
        _run_sensor(errors={"form_gone": _http_error(500)})


def test_list_responses_leaves_retries_to_googleapiclient():
    resource = GoogleFormsResource()
    resource._resource = MagicMock()

    execute = resource._resource.responses.return_value.list.return_value.execute
    execute.return_value = {"responses": []}

    resource.list_responses(form_id="f", pageSize=1)

    execute.assert_called_once_with(num_retries=2)
