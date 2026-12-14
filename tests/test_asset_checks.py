from dagster import AssetKey

from teamster.core.asset_checks import check_avro_schema_valid


def _check(field_names: list[str], records: list[dict]):
    schema = {"fields": [{"name": n} for n in field_names]}
    return check_avro_schema_valid(
        asset_key=AssetKey("x"), records=records, schema=schema
    )


def _extras(result) -> set[str]:
    value = result.metadata["extras"].value
    return set(value.split(", ")) if value else set()


def test_filler_extras_pass_when_schema_has_filler():
    result = _check(["a", "filler"], [{"a": 1, "filler_1": None, "filler_12": None}])
    assert result.passed is True
    assert result.metadata["extras"].value == ""


def test_real_extra_still_warns_beside_fillers():
    result = _check(
        ["a", "filler"],
        [{"a": 1, "filler_1": None, "new_col": 2, "filler_1a": 3}],
    )
    assert result.passed is False
    assert _extras(result) == {"new_col", "filler_1a"}


def test_filler_extras_warn_without_filler_field():
    result = _check(["a"], [{"a": 1, "filler_1": None}])
    assert result.passed is False
    assert result.metadata["extras"].value == "filler_1"
