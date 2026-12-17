from datetime import datetime
from urllib.parse import urlparse

import fastavro
from dagster import Any, InputContext, MultiPartitionKey, OutputContext
from dagster_gcp.gcs import GCSPickleIOManager, PickledObjectGCSIOManager
from dagster_shared.utils.cached_method import cached_method
from google.api_core.exceptions import Forbidden, ServiceUnavailable, TooManyRequests
from google.cloud.storage import Bucket
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)
from upath import UPath

from teamster.core.utils.classes import CustomJSONEncoder, FiscalYear


@retry(
    retry=retry_if_exception_type((TooManyRequests, Forbidden, ServiceUnavailable)),
    stop=stop_after_attempt(5),
    wait=wait_exponential_jitter(initial=0.1, max=0.8, jitter=0.1),
    reraise=True,
)
def _upload_from_filename(bucket: Bucket, path: UPath, filename: Any) -> None:
    bucket.blob(blob_name=str(path)).upload_from_filename(filename=filename)


class GCSUPathIOManager(PickledObjectGCSIOManager):
    def _parse_datetime_partition_value(self, partition_value: str) -> datetime | None:
        datetime_formats = ["%Y-%m-%d", "%Y-%m-%dT%H:%M:%S%z", "%m/%d/%Y"]

        for fmt in datetime_formats:
            try:
                return datetime.strptime(partition_value, fmt)
            except ValueError:
                continue

        return None

    def _get_hive_partition(
        self, partition_value: str, partition_key: str = "key"
    ) -> str:
        dt = self._parse_datetime_partition_value(partition_value)

        if dt is None:
            return f"_dagster_partition_{partition_key}={partition_value}"

        return "/".join(
            [
                "_dagster_partition_fiscal_year="
                + str(FiscalYear(datetime=dt, start_month=7).fiscal_year),
                f"_dagster_partition_date={dt.date().isoformat()}",
                f"_dagster_partition_hour={dt.strftime('%H')}",
                f"_dagster_partition_minute={dt.strftime('%M')}",
            ]
        )

    def _formatted_multipartitioned_path(self, partition_key: MultiPartitionKey) -> str:
        ordered_dimension_keys = []

        for key, value in sorted(
            partition_key.keys_by_dimension.items(), key=lambda x: x[0]
        ):
            ordered_dimension_keys.append(
                self._get_hive_partition(partition_key=key, partition_value=value)
            )

        return "/".join(ordered_dimension_keys)

    def _get_paths_for_partitions(
        self, context: InputContext | OutputContext
    ) -> dict[str, UPath]:
        if not context.has_asset_partitions:
            raise TypeError(
                f"Detected {context.dagster_type.typing_type} input type but the asset"
                " is not partitioned"
            )

        formatted_partition_keys = {
            partition_key: (
                self._formatted_multipartitioned_path(partition_key)
                if isinstance(partition_key, MultiPartitionKey)
                else self._get_hive_partition(partition_value=partition_key)
            )
            for partition_key in context.asset_partition_keys
        }

        return {
            partition_key: self._with_extension(
                self.get_path_for_partition(
                    context=context,
                    path=self._get_path_without_extension(context),
                    partition=partition,
                )
            )
            / "data"
            for partition_key, partition in formatted_partition_keys.items()
        }

    def _get_path(self, context: InputContext | OutputContext) -> UPath:
        return super()._get_path(context) / "data"


class AvroGCSIOManager(GCSUPathIOManager):
    def __init__(
        self,
        bucket: str,
        client: Any | None = None,
        prefix: str = "dagster",
        test: bool = False,
    ):
        self.test = test

        super().__init__(bucket, client, prefix)

    def load_from_path(self, context: InputContext, path: UPath) -> Any:
        blob = self.bucket_obj.blob(blob_name=str(path))

        with blob.open(mode="rb") as fo:
            # trunk-ignore(pyright/reportArgumentType)
            reader = fastavro.reader(fo=fo)

            records = [record for record in reader]

        return (records, reader.writer_schema)

    def dump_to_path(self, context: OutputContext, obj: Any, path: UPath) -> None:
        bucket_obj: Bucket = self.bucket_obj

        # trunk-ignore(bandit/B108): intentional /tmp/dagster transient dir
        base_dir = UPath("/tmp/dagster") if self.test else UPath("env")

        records, schema = obj

        local_path = base_dir / path

        if self.test:
            import json

            test_path = base_dir / "test" / path.with_suffix(".json")

            test_path.parent.mkdir(parents=True, exist_ok=True)
            with test_path.open("w") as f:
                json.dump(obj=records, fp=f, cls=CustomJSONEncoder)

        context.log.info(f"Writing records to {local_path}")
        local_path.parent.mkdir(parents=True, exist_ok=True)

        with local_path.open(mode="wb") as fo:
            fastavro.writer(
                fo=fo,
                schema=fastavro.parse_schema(schema),
                records=records,
                codec="snappy",
            )

        if self.path_exists(path):
            context.log.warning(f"Existing GCS key: {path}")

        _upload_from_filename(bucket=bucket_obj, path=path, filename=local_path)


class FileGCSIOManager(GCSUPathIOManager):
    def load_from_path(self, context: InputContext, path: UPath) -> Any:
        return urlparse(self._uri_for_path(path))

    def dump_to_path(self, context: OutputContext, obj: Any, path: UPath) -> None:
        bucket_obj: Bucket = self.bucket_obj

        if self.path_exists(path):
            context.log.warning(f"Removing existing GCS key: {path}")
            self.unlink(path)

        _upload_from_filename(bucket=bucket_obj, path=path, filename=obj)


class GCSIOManager(GCSPickleIOManager):
    object_type: str
    test: bool = False

    @property
    @cached_method
    def _internal_io_manager(
        self,
    ) -> AvroGCSIOManager | PickledObjectGCSIOManager | None:
        if self.object_type == "avro":
            return AvroGCSIOManager(
                bucket=self.gcs_bucket,
                client=self.gcs.get_client(),
                prefix=self.gcs_prefix,
                test=self.test,
            )
        if self.object_type == "file":
            return FileGCSIOManager(
                bucket=self.gcs_bucket,
                client=self.gcs.get_client(),
                prefix=self.gcs_prefix,
            )
        elif self.object_type == "pickle":
            return PickledObjectGCSIOManager(
                bucket=self.gcs_bucket,
                client=self.gcs.get_client(),
                prefix=self.gcs_prefix,
            )
        else:
            return None
