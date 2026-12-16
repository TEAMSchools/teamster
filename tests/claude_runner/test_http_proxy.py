import http.client
import importlib.util
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

_MODULE = Path(__file__).parents[2] / ".k8s/claude-runner/http-proxy/http_proxy.py"
_spec = importlib.util.spec_from_file_location("http_proxy", _MODULE)
assert _spec and _spec.loader
http_proxy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(http_proxy)


class FakeSession:
    def __init__(self):
        self.calls = []
        self.respond()

    def respond(self, status=200, body=b"ok", headers=None):
        r = requests.Response()
        r.status_code = status
        r._content = body
        r.headers.update(headers or {})
        self._response = r

    def request(self, method, url, **kw):
        self.calls.append(
            SimpleNamespace(
                method=method,
                url=url,
                headers=dict(kw.get("headers") or {}),
                allow_redirects=kw.get("allow_redirects"),
                data=kw.get("data"),
            )
        )
        return self._response


class Proxy:
    def __init__(self, server, fake):
        self.server = server
        self.fake = fake
        self.scopes_seen: list = []

    def get(self, path, headers=None, method="GET"):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port)
        conn.request(method, path, headers=headers or {})
        resp = conn.getresponse()
        out = (resp.status, dict(resp.getheaders()), resp.read())
        conn.close()
        return out


@pytest.fixture
def proxy(tmp_path):
    secret = tmp_path / "secret"
    secret.write_text("k-123\n")
    config = http_proxy.load_config(
        {
            "PROXY_MODE": "header",
            "PROXY_UPSTREAM": "https://api.overgrad.com",
            "PROXY_HEADER_NAME": "ApiKey",
            "PROXY_SECRET_PATH": str(secret),
        }
    )
    fake = FakeSession()
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), http_proxy.make_handler(config, fake)
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield Proxy(server, fake)
    server.shutdown()
    server.server_close()


def test_header_mode_adds_secret_header(proxy):
    status, _, _ = proxy.get("/api/v1/students?page=1")
    call = proxy.fake.calls[0]
    assert status == 200
    assert call.url == "https://api.overgrad.com/api/v1/students?page=1"
    assert call.headers["ApiKey"] == "k-123"
    assert call.allow_redirects is False


def test_upstream_is_fixed_whatever_the_host_header(proxy):
    proxy.get("/x", headers={"Host": "evil.example.com"})
    proxy.get("http://evil.example.com/x")  # absolute-form request line
    assert len(proxy.fake.calls) == 2
    assert all(c.url.startswith("https://api.overgrad.com/") for c in proxy.fake.calls)
    assert "Host" not in proxy.fake.calls[0].headers


def test_redirect_is_not_followed_or_passed(proxy):
    proxy.fake.respond(status=302, headers={"Location": "https://x/?k=k-123"})
    status, headers, body = proxy.get("/x")
    assert status == 502
    assert "Location" not in headers
    assert b"k-123" not in body


def test_secret_is_scrubbed_from_error_body_and_headers(proxy):
    proxy.fake.respond(
        status=500, body=b"bad key k-123 and k%2D123", headers={"X-Echo": "k-123"}
    )
    status, headers, body = proxy.get("/x")
    assert status == 500
    assert b"k-123" not in body and b"k%2D123" not in body
    assert "k-123" not in headers.get("X-Echo", "")


def test_client_supplied_secret_header_is_replaced(proxy):
    proxy.get("/x", headers={"ApiKey": "attacker"})
    proxy.get("/x", headers={"apikey": "attacker"})
    for call in proxy.fake.calls:
        assert call.headers["ApiKey"] == "k-123"
        assert [k for k in call.headers if k.lower() == "apikey"] == ["ApiKey"]


def test_healthz_does_not_call_upstream(proxy):
    assert proxy.get("/healthz")[0] == 200
    assert proxy.fake.calls == []


def test_load_config_rejects_unknown_mode():
    with pytest.raises(ValueError):
        http_proxy.load_config({"PROXY_MODE": "bogus"})


def test_make_handler_rejects_unknown_mode():
    config = http_proxy.ProxyConfig(mode="bogus")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        http_proxy.make_handler(config, FakeSession())


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_write_methods_get_405_and_never_reach_upstream(proxy, method):
    status, _, _ = proxy.get("/api/v1/students", method=method)
    assert status == 405
    assert proxy.fake.calls == []


@pytest.mark.parametrize("target", ["@evil.com/x", ".evil.com/x"])
def test_target_that_rewrites_the_host_is_rejected(proxy, target):
    status, _, _ = proxy.get(target)
    assert status == 400
    assert proxy.fake.calls == []


def test_client_accept_encoding_is_not_forwarded(proxy):
    proxy.get("/x", headers={"Accept-Encoding": "br"})
    assert proxy.fake.calls[0].headers["Accept-Encoding"] == "identity"


def test_undecoded_content_encoding_is_blocked(proxy):
    proxy.fake.respond(body=b"\x00k-123", headers={"Content-Encoding": "br"})
    status, _, body = proxy.get("/x")
    assert status == 502
    assert b"k-123" not in body


def _start(config, fake):
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), http_proxy.make_handler(config, fake)
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def dl_proxy(tmp_path):
    (tmp_path / "1234").write_text("dl-key\n")
    (tmp_path / "5678").write_text("dl-key-2\n")
    (tmp_path / "subdomain").write_text("kippnj\n")
    config = http_proxy.load_config(
        {
            "PROXY_MODE": "deanslist",
            "PROXY_UPSTREAM": "https://ignored.example.com",
            "PROXY_SECRET_PATH": str(tmp_path),
        }
    )
    fake = FakeSession()
    server = _start(config, fake)
    yield Proxy(server, fake)
    server.shutdown()
    server.server_close()


@pytest.fixture
def g_proxy(monkeypatch):
    creds = SimpleNamespace(valid=False, token=None)

    def refresh(_request):
        creds.valid, creds.token = True, "tok-abc"

    creds.refresh = refresh
    seen = []
    monkeypatch.setattr(
        http_proxy, "google_credentials", lambda scopes: seen.append(scopes) or creds
    )
    config = http_proxy.load_config(
        {"PROXY_MODE": "google", "PROXY_GOOGLE_SCOPES": "s1,s2"}
    )
    fake = FakeSession()
    server = _start(config, fake)
    proxy = Proxy(server, fake)
    proxy.scopes_seen = seen
    yield proxy
    server.shutdown()
    server.server_close()


def test_deanslist_maps_school_to_key(dl_proxy):
    dl_proxy.get("/api/v1/students?x=1", headers={"X-School-Id": "1234"})
    call = dl_proxy.fake.calls[0]
    assert call.url.startswith("https://kippnj.deanslistsoftware.com/api/v1/students?")
    assert "apikey=dl-key" in call.url and "x=1" in call.url
    assert "X-School-Id" not in call.headers


@pytest.mark.parametrize(
    "headers", [{}, {"X-School-Id": "9999"}, {"X-School-Id": "abc"}]
)
def test_deanslist_unknown_school_is_400(dl_proxy, headers):
    status, _, _ = dl_proxy.get("/api/v1/students", headers=headers)
    assert status == 400
    assert dl_proxy.fake.calls == []


def test_deanslist_client_apikey_is_replaced(dl_proxy):
    dl_proxy.get("/x?apikey=attacker&APIKEY=attacker2", headers={"X-School-Id": "1234"})
    url = dl_proxy.fake.calls[0].url
    assert "attacker" not in url and url.count("apikey=") == 1


def test_deanslist_error_body_is_replaced_not_scrubbed(dl_proxy):
    dl_proxy.fake.respond(status=500, body=b'{"e":"dl\\u002dkey"}')
    status, _, body = dl_proxy.get("/x", headers={"X-School-Id": "1234"})
    assert status == 500
    assert body == b"upstream error 500"


def test_deanslist_success_body_is_scrubbed_of_every_school_key(dl_proxy):
    dl_proxy.fake.respond(body=b"dl-key and dl-key-2")
    _, _, body = dl_proxy.get("/x", headers={"X-School-Id": "1234"})
    assert body == b"[redacted] and [redacted]"


def test_google_mode_adds_bearer_and_scrubs_it(g_proxy):
    g_proxy.fake.respond(status=403, body=b"token tok-abc rejected")
    status, _, body = g_proxy.get(
        "/admin/directory/v1/users?customer=my_customer",
        headers={"Authorization": "Bearer attacker"},
    )
    call = g_proxy.fake.calls[0]
    assert call.url.startswith("https://admin.googleapis.com/admin/directory/v1/")
    assert call.headers["Authorization"] == "Bearer tok-abc"
    assert [k for k in call.headers if k.lower() == "authorization"] == [
        "Authorization"
    ]
    assert b"tok-abc" not in body
    assert g_proxy.scopes_seen == [("s1", "s2")]


@pytest.mark.parametrize(
    "config",
    [
        http_proxy.ProxyConfig(mode="header", upstream="https://a.example.com"),
        http_proxy.ProxyConfig(mode="deanslist"),
        http_proxy.ProxyConfig(mode="google"),
    ],
)
def test_make_handler_rejects_incomplete_config(config):
    with pytest.raises(ValueError):
        http_proxy.make_handler(config, FakeSession())
