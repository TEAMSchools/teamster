import io

import fastavro
import pytest
from dagster import AssetKey
from dagster_shared import check

from teamster.code_locations.kipptaf.level_data.grow.schema import (
    ASSET_SCHEMA,
    OBSERVATION_SCHEMA,
)
from teamster.core.asset_checks import check_avro_schema_valid


def test_observation_teacher_comments_in_schema():
    record = {"_id": "a", "teacherComments": "c"}

    result = check_avro_schema_valid(
        asset_key=AssetKey("observations"), records=[record], schema=OBSERVATION_SCHEMA
    )

    fo = io.BytesIO()
    fastavro.writer(
        fo=fo, schema=fastavro.parse_schema(OBSERVATION_SCHEMA), records=[record]
    )
    fo.seek(0)

    assert result.passed
    assert check.inst(next(fastavro.reader(fo)), dict)["teacherComments"] == "c"


@pytest.mark.parametrize("schema_key", ["generic-tags/meetingtypes", "meetings"])
@pytest.mark.parametrize("content", [[], ["v"]])
def test_checkbox_additional_field_writes(schema_key, content):
    # Grow sends a checkbox field's content as a list, with its options alongside
    record = {
        "_id": "a",
        "additionalFields": [
            {
                "_id": "b",
                "type": "checkbox",
                "content": content,
                "checkboxOptions": [{"value": "v", "label": "l", "description": ""}],
            }
        ],
    }

    fastavro.writer(
        fo=io.BytesIO(),
        schema=fastavro.parse_schema(ASSET_SCHEMA[schema_key]),
        records=[record],
    )
