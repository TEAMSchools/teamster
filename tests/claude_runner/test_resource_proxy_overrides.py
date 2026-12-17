"""Offline tests: Overgrad and DeansList resources can target a credential proxy."""

import ssl
from types import SimpleNamespace
from unittest.mock import MagicMock

import certifi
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


def test_ldap_default_is_ssl_ntlm(monkeypatch):
    from ldap3 import NTLM

    from teamster.libraries.ldap import resources as mod

    server, conn = MagicMock(), MagicMock()
    monkeypatch.setattr(mod, "Server", server)
    monkeypatch.setattr(mod, "Connection", conn)

    r = mod.LdapResource(
        host="10.0.0.1", port="636", user="u", password="p", server_name="ad.example"
    )
    r.setup_for_execution(build_init_resource_context())

    tls = server.call_args.kwargs["tls"]
    assert server.call_args.kwargs["use_ssl"] is True
    assert tls.validate == ssl.CERT_REQUIRED
    assert tls.ca_certs_file == certifi.where()
    assert tls.valid_names == ["ad.example"]
    assert conn.call_args.kwargs["authentication"] == NTLM
    assert conn.call_args.kwargs["user"] == "u"


def test_ldap_proxy_mode_is_plain_anonymous(monkeypatch):
    from teamster.libraries.ldap import resources as mod

    server, conn = MagicMock(), MagicMock()
    monkeypatch.setattr(mod, "Server", server)
    monkeypatch.setattr(mod, "Connection", conn)

    r = mod.LdapResource(host="ldap-proxy", port="389", use_ssl=False)
    r.setup_for_execution(build_init_resource_context())

    assert server.call_args.kwargs["use_ssl"] is False
    assert conn.call_args.kwargs["user"] is None
    assert conn.call_args.kwargs["password"] is None
    assert conn.call_args.kwargs["authentication"] is None


def test_directory_proxy_mode_uses_endpoint_and_no_credentials(monkeypatch):
    from google.auth.credentials import AnonymousCredentials

    from teamster.libraries.google.directory import resources as mod

    build, default = MagicMock(), MagicMock()
    monkeypatch.setattr(mod.discovery, "build", build)
    monkeypatch.setattr(mod, "default", default)

    endpoint = "http://directory.claude-proxies.svc:8080"
    r = mod.GoogleDirectoryResource(customer_id="C1", api_endpoint=endpoint)
    r.setup_for_execution(build_init_resource_context())

    default.assert_not_called()
    assert build.call_count == 1
    kwargs = build.call_args.kwargs
    assert kwargs["client_options"] == {"api_endpoint": endpoint}
    assert isinstance(kwargs["credentials"], AnonymousCredentials)


def test_directory_default_unchanged(monkeypatch):
    from google.auth.compute_engine import Credentials

    from teamster.libraries.google.directory import resources as mod

    default = MagicMock(return_value=(MagicMock(spec=Credentials), "p"))
    build = MagicMock()
    monkeypatch.setattr(mod, "default", default)
    monkeypatch.setattr(mod, "Signer", MagicMock())
    monkeypatch.setattr(mod.service_account, "Credentials", MagicMock())
    monkeypatch.setattr(mod.discovery, "build", build)

    r = mod.GoogleDirectoryResource(customer_id="C1")
    r.setup_for_execution(build_init_resource_context())

    default.assert_called_once()
    assert build.call_count == 2
    assert "client_options" not in build.call_args_list[0].kwargs
