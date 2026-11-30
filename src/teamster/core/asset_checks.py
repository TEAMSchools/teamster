import re

from dagster import (
    AssetCheckResult,
    AssetCheckSeverity,
    AssetCheckSpec,
    AssetKey,
    MetadataValue,
)


def build_check_spec_avro_schema_valid(asset: str | list[str]) -> AssetCheckSpec:
    return AssetCheckSpec(
        name="avro_schema_valid",
        asset=asset,
        description=(
            "Checks output records against the supplied schema and warns if any "
            "unexpected fields are discovered"
        ),
    )


def check_avro_schema_valid(
    asset_key: AssetKey, records: list[dict], schema: dict
) -> AssetCheckResult:
    record_fields = set().union([k for r in records for k in r.keys()])
    schema_fields = set(field["name"] for field in schema["fields"])

    extras = record_fields - schema_fields
    if "filler" in schema_fields:
        # Vendor spacer columns that FILLER_FIELD (collegeboard and pearson
        # library schemas) folds into one `filler` field.
        extras = {k for k in extras if not re.fullmatch(r"filler_\d+", k)}

    return AssetCheckResult(
        passed=len(extras) == 0,
        asset_key=asset_key,
        check_name="avro_schema_valid",
        metadata={"extras": MetadataValue.text(", ".join(extras))},
        severity=AssetCheckSeverity.WARN,
    )
