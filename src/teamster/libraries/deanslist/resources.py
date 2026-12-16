import builtins
import pathlib
import re
from collections.abc import Collection

import fastavro
import fastavro.types
from dagster import ConfigurableResource, DagsterLogManager, InitResourceContext
from dagster_shared import check
from pydantic import PrivateAttr
from requests import Response, Session
from requests.exceptions import HTTPError, RequestException

_REDACTED = "***"

_APIKEY_QUERY_PATTERN = re.compile(pattern=r"apikey=[^&\s]*", flags=re.IGNORECASE)


def redact_api_keys(text: str, api_keys: Collection[str] = ()) -> str:
    """Mask DeansList API keys in text bound for a log or an exception message.

    The credential travels as an ``apikey`` query parameter, so it appears in
    every rendered URL -- ``response.url``, ``response.request.url``, and the
    message ``requests`` builds for ``HTTPError`` -- as well as in any rendering
    of a params mapping that still carries it.

    Args:
        text: Text that may contain a key.
        api_keys: Known key values, masked literally so that renderings which do
            not use the ``apikey=`` query form (a params dict, for instance) are
            covered too. A ``Collection`` rather than an ``Iterable`` because
            callers pass the same object to more than one call -- a one-shot
            generator would silently redact nothing on the second.

    Returns:
        The text with every key occurrence replaced by ``***``.
    """
    redacted = _APIKEY_QUERY_PATTERN.sub(repl=f"apikey={_REDACTED}", string=text)

    for api_key in api_keys:
        if api_key:
            redacted = redacted.replace(api_key, _REDACTED)

    return redacted


def load_deanslist_config(
    key_dir: pathlib.Path,
) -> tuple[str, dict[int, str]]:
    subdomain = (key_dir / "subdomain").read_text().strip()

    api_key_map = {
        int(f.name): f.read_text().strip()
        for f in key_dir.iterdir()
        if f.is_file() and not f.name.startswith(".") and f.name.isdigit()
    }

    return subdomain, api_key_map


class DeansListResource(ConfigurableResource):
    # base_url points at a credential proxy (runner): no key directory is read
    # and the school travels as an X-School-Id header instead of an apikey
    api_key_dir: str | None = None
    base_url: str | None = None
    request_timeout: float = 60.0

    _session: Session = PrivateAttr(default_factory=Session)
    _base_url: str = PrivateAttr()
    _api_key_map: dict[int, str] = PrivateAttr()
    _log: DagsterLogManager = PrivateAttr()

    def setup_for_execution(self, context: InitResourceContext) -> None:
        self._log = check.not_none(value=context.log)

        if self.base_url is not None:
            self._api_key_map = {}
            self._base_url = self.base_url
            return

        if self.api_key_dir is None:
            raise ValueError("DeansListResource needs either base_url or api_key_dir")

        subdomain, self._api_key_map = load_deanslist_config(
            pathlib.Path(self.api_key_dir)
        )

        self._base_url = f"https://{subdomain}.deanslistsoftware.com/api"

    def _get_url(self, api_version: str, endpoint: str, *args):
        if api_version == "beta":
            return (
                f"{self._base_url}/{api_version}/export/get-{endpoint}"
                f"{'-data' if endpoint in ['behavior', 'homework', 'comm'] else ''}"
                ".php"
            )
        elif args:
            return f"{self._base_url}/{api_version}/{endpoint}/{'/'.join(args)}"
        else:
            return f"{self._base_url}/{api_version}/{endpoint}"

    def _request(
        self, method: str, url: str, school_id: int, params: dict, **kwargs
    ) -> Response:
        api_keys = self._api_key_map.values()

        self._log.info(
            redact_api_keys(
                text=f"GET:\t{url}\nSCHOOL_ID:\t{school_id}\nPARAMS:\t{params}",
                api_keys=api_keys,
            )
        )

        if self.base_url is not None:
            request_params = dict(params)
            kwargs["headers"] = {
                **kwargs.get("headers", {}),
                "X-School-Id": str(school_id),
            }
        else:
            api_key = self._api_key_map.get(school_id)

            if api_key is None:
                raise KeyError(
                    f"No DeansList API key for school_id {school_id} in "
                    f"{self.api_key_dir}: add a field labeled '{school_id}' to "
                    "the district's DeansList 1Password item, then re-sync the "
                    "secret."
                )

            # send the credential from a copy: `params` belongs to the caller
            # and is shared across an asset's partitions, so a key left behind
            # in it lands in the log line above on the next call
            request_params = {**params, "apikey": api_key}

        # a transport failure never reaches `raise_for_status` below, and its
        # message renders the URL too -- urllib3's MaxRetryError embeds
        # "url: <path>?apikey=<key>" -- so it needs the same redaction
        transport_error: RequestException | None = None
        maybe_response: Response | None = None

        try:
            maybe_response = self._session.request(
                method=method,
                url=url,
                params=request_params,
                timeout=self.request_timeout,
                **kwargs,
            )
        except RequestException as e:
            # rebuild as the same subclass: the retry predicate documented in
            # src/teamster/CLAUDE.md matches on (RequestsConnectionError,
            # Timeout, HTTPError), so flattening to the base class would break a
            # future tenacity wrapper here
            transport_error = type(e)(
                redact_api_keys(text=str(e), api_keys=api_keys), request=e.request
            )

        # raised outside the `except` block on purpose. `raise ... from None`
        # only sets __suppress_context__; __context__ still references the
        # original, whose message carries the unredacted URL, and any consumer
        # that walks the chain re-leaks the key. Raising once the block has
        # exited leaves __context__ None, so the original is unreachable.
        if transport_error is not None:
            raise transport_error

        response = check.not_none(value=maybe_response)

        http_error: HTTPError | None = None

        try:
            response.raise_for_status()
        except HTTPError as e:
            # `str(e)` is "<status> <Client|Server> Error: <reason> for url:
            # <url>" -- the rendered URL, api key and all. Not logged here: the
            # INFO line above carries the school, and Dagster logs the raised
            # exception on step failure, so an ERROR here would be a duplicate.
            message = redact_api_keys(text=str(e), api_keys=api_keys)

            http_error = HTTPError(message, response=response)

        if http_error is not None:
            raise http_error

        return response

    def get(
        self,
        api_version: str,
        endpoint: str,
        school_id: int,
        params: dict,
        *args,
        **kwargs,
    ):
        url = self._get_url(*args, api_version=api_version, endpoint=endpoint)

        response_json: dict = self._request(
            method="GET", url=url, school_id=school_id, params=params, **kwargs
        ).json()

        total_row_count = response_json.get("rowcount", 0) + response_json.get(
            "deleted_rowcount", 0
        )

        data = response_json.get("data", [])

        if isinstance(data, dict):
            data = [data]
            total_row_count = 1

        deleted_data = response_json.get("deleted_data", [])

        for d in deleted_data:
            d["is_deleted"] = True

        all_data = data + deleted_data

        return total_row_count, all_data

    def list(
        self,
        api_version: str,
        endpoint: str,
        school_id: int,
        params: dict,
        page_size: int = 250000,
        avro_schema: fastavro.types.Schema | None = None,
        *args,
        **kwargs,
    ) -> tuple[int, pathlib.Path | builtins.list[dict]]:
        page: int = 1
        total_pages: int = 2
        total_count: int = 0
        all_data: list[dict] = []

        data_filepath = pathlib.Path(
            f"env/deanslist/{endpoint}/{params['UpdatedSince']}/{school_id}/data.avro"
        ).absolute()

        url = self._get_url(*args, api_version=api_version, endpoint=endpoint)

        if avro_schema is not None:
            data_filepath.parent.mkdir(parents=True, exist_ok=True)

            with data_filepath.open("wb") as fo:
                fastavro.writer(
                    fo=fo,
                    schema=avro_schema,
                    records=[],
                    codec="snappy",
                    strict_allow_default=True,
                )

        fo = data_filepath.open("a+b")

        while page <= total_pages:
            # a copy, for the same reason `_request` copies before adding the
            # key: `params` belongs to the caller and is shared across an
            # asset's partitions
            request_params = {**params, "page_size": page_size, "page": page}

            response_json = self._request(
                method="GET",
                url=url,
                school_id=school_id,
                params=request_params,
                **kwargs,
            ).json()

            total_count = response_json["total_count"]
            total_pages = response_json["total_pages"]
            data = response_json["data"]

            if avro_schema is not None:
                fastavro.writer(
                    fo=fo,
                    schema=avro_schema,
                    records=data,
                    codec="snappy",
                    strict_allow_default=True,
                )
            else:
                all_data.extend(data)

            page += 1

        fo.close()

        if avro_schema is not None:
            return int(total_count), data_filepath
        else:
            return int(total_count), all_data
