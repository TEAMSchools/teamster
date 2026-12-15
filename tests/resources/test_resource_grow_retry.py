"""Offline retry tests for ``GrowResource``.

Kept separate from ``test_resource_grow.py``, whose tests hit the live Grow API.
"""

import logging
import types

import pytest
from requests.exceptions import ChunkedEncodingError
from requests.exceptions import ConnectionError as RequestsConnectionError
from requests.exceptions import HTTPError
from tenacity import wait_none

from teamster.libraries.level_data.grow.resources import (
    GrowAPIError,
    GrowResource,
    GrowServerError,
)


class _FakeResponse:
    def __init__(self, status_code: int, text: str = "", json_body: dict | None = None):
        self.status_code = status_code
        self.text = text
        self._json_body = json_body if json_body is not None else {"ok": True}

    def json(self) -> dict:
        return self._json_body

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise HTTPError(f"{self.status_code} Server Error", response=self)  # pyright: ignore[reportArgumentType]


def _build_offline_resource(request_fn) -> GrowResource:
    """Instantiate the resource without the network setup_for_execution path."""
    grow = GrowResource(client_id="x", client_secret="x", district_id="x")

    object.__setattr__(grow, "_session", types.SimpleNamespace(request=request_fn))
    object.__setattr__(grow, "_log", logging.getLogger("test_grow"))
    object.__setattr__(
        grow, "_default_params", {"limit": 100, "district": "x", "skip": 0}
    )

    return grow


def test_put_retries_on_server_error(monkeypatch: pytest.MonkeyPatch):
    """A 5xx on a PUT is a transient gateway failure and must be retried.

    Regression: a single 502 on a user update failed permanently, recorded an
    entry in the ``zero_api_errors`` check, and fired a WARN alert for work the
    next daily sync would have redone anyway.
    """
    # make tenacity backoff instant for the test
    monkeypatch.setattr(GrowResource._request.retry, "wait", wait_none())  # pyright: ignore[reportFunctionMemberAccess]

    calls = {"n": 0}

    def request_fn(method: str, url: str, **kwargs) -> _FakeResponse:
        calls["n"] += 1

        if calls["n"] < 3:
            return _FakeResponse(502, "502 Server Error")

        return _FakeResponse(200)

    grow = _build_offline_resource(request_fn)

    assert grow.put("users", "abc", json={"name": "x"}) == {"ok": True}
    assert calls["n"] == 3


def test_get_retries_on_server_error(monkeypatch: pytest.MonkeyPatch):
    """A 5xx on the single-record GET branch retries.

    ``get`` carries its own retry for ``GrowIncompleteResponseError``, so this
    covers the inner ``_request`` retry running nested inside that outer loop.
    """
    monkeypatch.setattr(GrowResource._request.retry, "wait", wait_none())  # pyright: ignore[reportFunctionMemberAccess]

    calls = {"n": 0}

    def request_fn(method: str, url: str, **kwargs) -> _FakeResponse:
        calls["n"] += 1

        if calls["n"] < 3:
            return _FakeResponse(502, "502 Server Error")

        return _FakeResponse(200, json_body={"_id": "abc"})

    grow = _build_offline_resource(request_fn)
    response = grow.get("users", "abc")

    assert response["data"] == [{"_id": "abc"}]
    assert calls["n"] == 3


def test_get_paginated_retries_on_server_error(monkeypatch: pytest.MonkeyPatch):
    """A 5xx mid-pagination retries that page and the pull still completes."""
    monkeypatch.setattr(GrowResource._request.retry, "wait", wait_none())  # pyright: ignore[reportFunctionMemberAccess]
    monkeypatch.setattr(GrowResource.get.retry, "wait", wait_none())  # pyright: ignore[reportFunctionMemberAccess]

    calls = {"n": 0}

    def request_fn(method: str, url: str, **kwargs) -> _FakeResponse:
        calls["n"] += 1

        if calls["n"] == 1:
            return _FakeResponse(502, "502 Server Error")

        return _FakeResponse(200, json_body={"count": 1, "data": [{"_id": "abc"}]})

    grow = _build_offline_resource(request_fn)
    response = grow.get("users")

    assert response["count"] == 1
    assert response["data"] == [{"_id": "abc"}]
    assert calls["n"] == 2


def test_connection_error_retries_then_surfaces_as_grow_api_error(
    monkeypatch: pytest.MonkeyPatch,
):
    """A connection-level failure retries, then lands as a catchable error.

    Regression: an unwrapped ``requests`` ConnectionError is not a
    ``GrowAPIError``, so ``grow_user_sync`` would crash instead of recording it
    in the check's error list.
    """
    monkeypatch.setattr(GrowResource._request.retry, "wait", wait_none())  # pyright: ignore[reportFunctionMemberAccess]

    calls = {"n": 0}

    def request_fn(method: str, url: str, **kwargs) -> _FakeResponse:
        calls["n"] += 1

        raise RequestsConnectionError("connection reset by peer")

    grow = _build_offline_resource(request_fn)

    with pytest.raises(GrowAPIError):
        grow.put("users", "abc", json={"name": "x"})

    assert calls["n"] == 3


def test_chunked_encoding_error_retries(monkeypatch: pytest.MonkeyPatch):
    """A body truncated mid-stream retries like a reset connection.

    Regression: Grow dropped the ``observations`` page 1771 bytes short and
    ``requests`` raised ``ChunkedEncodingError``, which is not a
    ``ConnectionError``, so the step failed on the first attempt.
    """
    monkeypatch.setattr(GrowResource._request.retry, "wait", wait_none())  # pyright: ignore[reportFunctionMemberAccess]

    calls = {"n": 0}

    def request_fn(method: str, url: str, **kwargs) -> _FakeResponse:
        calls["n"] += 1

        raise ChunkedEncodingError("Connection broken: IncompleteRead")

    grow = _build_offline_resource(request_fn)

    with pytest.raises(GrowAPIError):
        grow.put("users", "abc", json={"name": "x"})

    assert calls["n"] == 3


def test_connection_error_on_post_does_not_retry(monkeypatch: pytest.MonkeyPatch):
    """POST stays non-idempotent for connection failures too."""
    monkeypatch.setattr(GrowResource._request.retry, "wait", wait_none())  # pyright: ignore[reportFunctionMemberAccess]

    calls = {"n": 0}

    def request_fn(method: str, url: str, **kwargs) -> _FakeResponse:
        calls["n"] += 1

        raise RequestsConnectionError("connection reset by peer")

    grow = _build_offline_resource(request_fn)

    with pytest.raises(GrowAPIError) as excinfo:
        grow.post("users", json={"name": "x"})

    assert not isinstance(excinfo.value, GrowServerError)
    assert calls["n"] == 1


def test_post_does_not_retry_on_server_error(monkeypatch: pytest.MonkeyPatch):
    """A 5xx on a POST is not retried: the create may have landed server-side."""
    monkeypatch.setattr(GrowResource._request.retry, "wait", wait_none())  # pyright: ignore[reportFunctionMemberAccess]

    calls = {"n": 0}

    def request_fn(method: str, url: str, **kwargs) -> _FakeResponse:
        calls["n"] += 1

        return _FakeResponse(502, "502 Server Error")

    grow = _build_offline_resource(request_fn)

    with pytest.raises(GrowAPIError) as excinfo:
        grow.post("users", json={"name": "x"})

    assert not isinstance(excinfo.value, GrowServerError)
    assert calls["n"] == 1


def test_client_error_does_not_retry(monkeypatch: pytest.MonkeyPatch):
    """A 4xx is deterministic: surface it to the asset's error list immediately."""
    monkeypatch.setattr(GrowResource._request.retry, "wait", wait_none())  # pyright: ignore[reportFunctionMemberAccess]

    calls = {"n": 0}

    def request_fn(method: str, url: str, **kwargs) -> _FakeResponse:
        calls["n"] += 1

        return _FakeResponse(400, '{"message":"ValidationError"}')

    grow = _build_offline_resource(request_fn)

    with pytest.raises(GrowAPIError):
        grow.put("users", "abc", json={"name": "x"})

    assert calls["n"] == 1


def test_server_error_exhausts_retries_as_grow_api_error(
    monkeypatch: pytest.MonkeyPatch,
):
    """A persistent 5xx still lands in the asset's error list after retries.

    ``GrowServerError`` subclasses ``GrowAPIError``, so ``grow_user_sync``
    catches it without a change to the asset.
    """
    monkeypatch.setattr(GrowResource._request.retry, "wait", wait_none())  # pyright: ignore[reportFunctionMemberAccess]

    calls = {"n": 0}

    def request_fn(method: str, url: str, **kwargs) -> _FakeResponse:
        calls["n"] += 1

        return _FakeResponse(502, "502 Server Error")

    grow = _build_offline_resource(request_fn)

    with pytest.raises(GrowAPIError):
        grow.delete("users", "abc")

    assert calls["n"] == 3


def _patch_fetch_token(monkeypatch: pytest.MonkeyPatch, outcomes: list) -> dict:
    """Make ``OAuth2Session.fetch_token`` raise or return each outcome in turn."""
    from requests_oauthlib import OAuth2Session

    monkeypatch.setattr(GrowResource._get_access_token.retry, "wait", wait_none())  # pyright: ignore[reportFunctionMemberAccess]
    calls = {"n": 0}

    def fake_fetch_token(self, **kwargs):
        outcome = outcomes[calls["n"]]
        calls["n"] += 1
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(OAuth2Session, "fetch_token", fake_fetch_token)
    return calls


@pytest.mark.parametrize(
    "error_name",
    ["MissingTokenError", "ServerError", "TemporarilyUnavailableError", None],
)
def test_token_fetch_retries_transient_errors(
    monkeypatch: pytest.MonkeyPatch, error_name: str | None
):
    """A transient token-endpoint failure is retried, then the token returns."""
    from oauthlib.oauth2.rfc6749 import errors

    error = getattr(errors, error_name)() if error_name else RequestsConnectionError()
    calls = _patch_fetch_token(monkeypatch, [error, {"access_token": "t"}])
    grow = GrowResource(client_id="x", client_secret="x", district_id="x")

    assert grow._get_access_token() == {"access_token": "t"}
    assert calls["n"] == 2


def test_token_fetch_does_not_retry_bad_credentials(monkeypatch: pytest.MonkeyPatch):
    """Rejected credentials will not recover, so they fail on the first try."""
    from oauthlib.oauth2.rfc6749.errors import InvalidClientError

    calls = _patch_fetch_token(monkeypatch, [InvalidClientError()])
    grow = GrowResource(client_id="x", client_secret="x", district_id="x")

    with pytest.raises(InvalidClientError):
        grow._get_access_token()
    assert calls["n"] == 1
