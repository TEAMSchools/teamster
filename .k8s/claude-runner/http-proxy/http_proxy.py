"""Credential-injecting HTTP proxy for the Claude runner.

The runner calls this proxy; the proxy adds the vendor credential and forwards
to one fixed upstream. The credential never reaches the runner: every response
is scrubbed, and redirects are never followed or passed through.
"""

import os
import re
import sys
import urllib.parse
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Literal

import requests

HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "proxy-connection",
}
# requests already decoded the body, so these no longer describe it
DROPPED_RESPONSE_HEADERS = HOP_BY_HOP | {"content-length", "content-encoding"}
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")


@dataclass(frozen=True)
class ProxyConfig:
    mode: Literal["header", "deanslist", "google"]
    upstream: str | None = None
    header_name: str | None = None
    secret_path: Path | None = None
    google_scopes: tuple[str, ...] = ()
    listen_port: int = 8080


def load_config(environ: Mapping[str, str]) -> ProxyConfig:
    mode = environ.get("PROXY_MODE", "")
    if mode != "header":
        # deanslist and google modes arrive in a later task
        raise ValueError(f"unsupported PROXY_MODE: {mode!r}")

    upstream = environ.get("PROXY_UPSTREAM")
    header_name = environ.get("PROXY_HEADER_NAME")
    secret_path = environ.get("PROXY_SECRET_PATH")
    if not (upstream and header_name and secret_path):
        raise ValueError(
            "header mode needs PROXY_UPSTREAM, PROXY_HEADER_NAME, PROXY_SECRET_PATH"
        )

    return ProxyConfig(
        mode="header",
        upstream=upstream.rstrip("/"),
        header_name=header_name,
        secret_path=Path(secret_path),
        google_scopes=tuple(
            s for s in environ.get("PROXY_GOOGLE_SCOPES", "").split(",") if s
        ),
        listen_port=int(environ.get("PROXY_LISTEN_PORT", "8080")),
    )


def scrub(data: bytes, secrets: Iterable[str]) -> bytes:
    for secret in secrets:
        if not secret:
            continue
        # each byte may appear literally or %-encoded, in any mix, so this also
        # covers urllib.parse.quote forms and partial encodings like k%2D123
        pattern = b"".join(
            b"(?:" + re.escape(bytes([b])) + b"|%" + f"{b:02x}".encode() + b")"
            for b in secret.encode()
        )
        data = re.sub(pattern, b"[redacted]", data, flags=re.IGNORECASE)
    return data


def make_handler(
    config: ProxyConfig, session: requests.Session
) -> type[BaseHTTPRequestHandler]:
    secret = config.secret_path.read_text().strip()
    header_name = config.header_name
    upstream_netloc = urllib.parse.urlsplit(config.upstream).netloc

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, headers: Mapping[str, str], body: bytes):
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _forward(self):
            # Only path and query survive; an absolute-form target's host is dropped
            parts = urllib.parse.urlsplit(self.path)
            if parts.path == "/healthz":
                return self._send(200, {}, b"ok")

            # A target like "@evil.com/x" would otherwise rewrite the URL's host
            if not parts.path.startswith("/"):
                return self._send(400, {}, b"bad request target")
            target = config.upstream + parts.path
            if parts.query:
                target += "?" + parts.query
            if urllib.parse.urlsplit(target).netloc != upstream_netloc:
                return self._send(400, {}, b"bad request target")

            headers = {
                k: v
                for k, v in self.headers.items()
                if k.lower() not in HOP_BY_HOP
                and k.lower() not in ("host", header_name.lower())
            }
            headers[header_name] = secret
            # An encoding requests cannot decode would hide the secret from scrub
            headers = {
                k: v for k, v in headers.items() if k.lower() != "accept-encoding"
            }
            headers["Accept-Encoding"] = "identity"

            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else None

            try:
                resp = session.request(
                    self.command,
                    target,
                    headers=headers,
                    data=body,
                    allow_redirects=False,
                    timeout=60,
                )
            except requests.RequestException:
                return self._send(502, {}, b"upstream request failed")

            if 300 <= resp.status_code < 400:
                return self._send(502, {}, b"upstream redirect blocked")

            if resp.headers.get("Content-Encoding", "identity").lower() != "identity":
                return self._send(502, {}, b"upstream encoding blocked")

            out_headers = {
                k: scrub(v.encode(), [secret]).decode()
                for k, v in resp.headers.items()
                if k.lower() not in DROPPED_RESPONSE_HEADERS
            }
            self._send(resp.status_code, out_headers, scrub(resp.content, [secret]))

        def log_message(self, format, *args):  # noqa: A002
            # request lines can carry query-string secrets; log method only
            sys.stderr.write(f"{self.command} -> proxy\n")

    for method in METHODS:
        setattr(Handler, f"do_{method}", Handler._forward)
    return Handler


def serve(config: ProxyConfig) -> None:
    server = ThreadingHTTPServer(
        ("0.0.0.0", config.listen_port),  # noqa: S104
        make_handler(config, requests.Session()),
    )
    server.serve_forever()


if __name__ == "__main__":
    serve(load_config(os.environ))
