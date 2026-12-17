import io

import fastavro
import pytest
from dagster import AssetKey

from teamster.code_locations.kipptaf.level_data.grow.schema import (
    ASSET_SCHEMA,
    OBSERVATION_SCHEMA,
)
from teamster.core.asset_checks import check_avro_schema_valid


def test_observation_teacher_comments_in_schema():
    result = check_avro_schema_valid(
        asset_key=AssetKey("observations"),
        records=[{"_id": "a", "teacherComments": "c"}],
        schema=OBSERVATION_SCHEMA,
    )

    assert result.passed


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
