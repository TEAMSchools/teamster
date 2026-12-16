"""Offline tests: Overgrad and DeansList resources can target a credential proxy."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from dagster import build_init_resource_context

from teamster.libraries.deanslist.resources import DeansListResource
from teamster.libraries.overgrad.resources import OvergradResource

OVERGRAD_PROXY = "http://overgrad.claude-proxies.svc:8080/api"
DEANSLIST_PROXY = "http://deanslist.claude-proxies.svc:8080/api"


def test_overgrad_default_is_prod_url_with_key():
    r = OvergradResource(api_key="k")
    assert r.base_url == "https://api.overgrad.com/api"
    r.setup_for_execution(build_init_resource_context())
    assert r._session.headers["ApiKey"] == "k"
    assert r._get_url("students") == "https://api.overgrad.com/api/v1/students"


def test_overgrad_proxy_mode_sends_no_key():
    r = OvergradResource(base_url=OVERGRAD_PROXY)
    r.setup_for_execution(build_init_resource_context())
    assert "ApiKey" not in r._session.headers
    assert r._get_url("students") == f"{OVERGRAD_PROXY}/v1/students"


def test_deanslist_proxy_mode_sends_school_header_not_key():
    r = DeansListResource(base_url=DEANSLIST_PROXY)
    r.setup_for_execution(build_init_resource_context())

    sent = []

    def fake_request(**kwargs):
        sent.append(kwargs)
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"rowcount": 0, "data": []},
        )

    object.__setattr__(r, "_session", SimpleNamespace(request=fake_request))
    object.__setattr__(r, "_log", MagicMock())

    r.get(api_version="v1", endpoint="students", school_id=1234, params={"a": 1})

    assert sent[0]["url"].startswith(DEANSLIST_PROXY)
    assert "apikey" not in sent[0]["params"]
    assert sent[0]["headers"]["X-School-Id"] == "1234"


def test_deanslist_default_still_requires_key_dir():
    r = DeansListResource()  # neither base_url nor api_key_dir
    with pytest.raises(ValueError, match="base_url"):
        r.setup_for_execution(build_init_resource_context())
