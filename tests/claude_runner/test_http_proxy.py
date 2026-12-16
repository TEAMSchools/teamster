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


def test_load_config_requires_upstream_and_secret(tmp_path):
    with pytest.raises(ValueError):
        http_proxy.load_config({"PROXY_MODE": "header"})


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
