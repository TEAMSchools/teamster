import importlib
import json
from collections.abc import Sequence
from unittest.mock import MagicMock

import pytest
from dagster import AssetKey, RunRequest, SensorResult, build_sensor_context
from dagster_shared import check
from paramiko import SFTPAttributes

from teamster.code_locations.kippnewark.edplan.sensors import sftp_sensor

NJSMART_KEY = AssetKey(["kippnewark", "edplan", "njsmart_powerschool"])
SECTION_504_KEY = AssetKey(["kippnewark", "edplan", "section_504_student_report"])


def _evaluate(
    filenames: list[str],
    sensor=sftp_sensor,
    cursor: str | None = None,
    mtime: int = 1794500000,
    size: int = 100,
) -> SensorResult:
    files = []
    for filename in filenames:
        attr = SFTPAttributes()
        attr.filename = filename
        attr.st_mtime = mtime
        attr.st_size = size
        files.append((attr, f"Reports/{filename}"))

    ssh = MagicMock()
    ssh.listdir_attr_r_or_skip.return_value = files

    return check.inst(
        sensor(
            context=build_sensor_context(sensor_name=sensor.name, cursor=cursor),
            ssh_edplan=ssh,
        ),
        SensorResult,
    )


def _run_sensor(
    filenames: list[str], sensor=sftp_sensor, cursor: str | None = None
) -> Sequence[RunRequest]:
    return check.not_none(
        _evaluate(filenames, sensor=sensor, cursor=cursor).run_requests
    )


def test_both_files_request_one_run_per_asset():
    run_requests = _run_sensor(
        ["NJSMART-PowerSchool.txt", "EDPlan-504StudentReport.csv"]
    )

    assert len(run_requests) == 2
    assert {tuple(r.asset_selection or []) for r in run_requests} == {
        (NJSMART_KEY,),
        (SECTION_504_KEY,),
    }
    assert len({r.run_key for r in run_requests}) == 2

    by_key = {r.asset_selection[0]: r for r in run_requests if r.asset_selection}
    assert by_key[NJSMART_KEY].partition_key is not None
    assert by_key[SECTION_504_KEY].partition_key is None


def test_paterson_export_requests_its_njsmart_asset():
    from teamster.code_locations.kipppaterson.edplan.sensors import (
        sftp_sensor as paterson_sensor,
    )

    run_requests = _run_sensor(
        ["EDPlan Special Education Data Export.txt", "NJSMART-PowerSchool.txt"],
        sensor=paterson_sensor,
    )

    assert len(run_requests) == 1
    assert run_requests[0].asset_selection == [
        AssetKey(["kipppaterson", "edplan", "njsmart_powerschool"])
    ]


def test_one_asset_cursor_does_not_suppress_the_other():
    cursor = json.dumps({NJSMART_KEY.to_python_identifier(): 9e9})

    run_requests = _run_sensor(
        ["NJSMART-PowerSchool.txt", "EDPlan-504StudentReport.csv"], cursor=cursor
    )

    assert len(run_requests) == 1
    assert run_requests[0].asset_selection == [SECTION_504_KEY]


def test_only_njsmart_file_requests_only_njsmart():
    run_requests = _run_sensor(["NJSMART-PowerSchool.txt"])

    assert len(run_requests) == 1
    assert run_requests[0].asset_selection == [NJSMART_KEY]


@pytest.mark.parametrize(
    ("region", "njsmart_file"),
    [
        ("kippcamden", "NJSMART-PowerSchool.txt"),
        ("kipppaterson", "EDPlan Special Education Data Export.txt"),
    ],
)
def test_region_sensor_requests_its_504_asset(region, njsmart_file):
    sensor = importlib.import_module(
        f"teamster.code_locations.{region}.edplan.sensors"
    ).sftp_sensor

    run_requests = _run_sensor(
        [njsmart_file, "EDPlan-504StudentReport.csv"], sensor=sensor
    )

    assert {tuple(r.asset_selection or []) for r in run_requests} == {
        (AssetKey([region, "edplan", "njsmart_powerschool"]),),
        (AssetKey([region, "edplan", "section_504_student_report"]),),
    }


def test_file_written_during_previous_tick_is_not_skipped():
    # mtime is below the previous tick's start but above the file-mtime cursor.
    key = NJSMART_KEY.to_python_identifier()
    first = _evaluate(["NJSMART-PowerSchool.txt"], mtime=1797399800)
    assert json.loads(check.not_none(first.cursor))[key] == 1797399800

    second = _evaluate(
        ["NJSMART-PowerSchool.txt"], cursor=first.cursor, mtime=1797399865
    )

    assert [r.asset_selection for r in second.run_requests or []] == [[NJSMART_KEY]]
    assert json.loads(check.not_none(second.cursor))[key] == 1797399865


def test_cursor_holds_when_no_run_is_requested():
    cursor = json.dumps({NJSMART_KEY.to_python_identifier(): 1797399800})

    result = _evaluate(["NJSMART-PowerSchool.txt"], cursor=cursor, size=0)

    assert not result.run_requests
    assert json.loads(check.not_none(result.cursor)) == json.loads(cursor)
