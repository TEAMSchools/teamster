"""Credential-injecting HTTP proxy for the Claude runner.

The runner calls this proxy; the proxy adds the vendor credential and forwards
to one fixed upstream. The credential never reaches the runner: every response
is scrubbed, and redirects are never followed or passed through.
"""

import os
import re
import sys
import threading
import urllib.parse
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Literal

import google.auth
import google.auth.iam
import requests
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import service_account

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
GOOGLE_UPSTREAM = "https://admin.googleapis.com"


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
    if mode not in ("header", "deanslist", "google"):
        raise ValueError(f"unsupported PROXY_MODE: {mode!r}")

    upstream = environ.get("PROXY_UPSTREAM")
    header_name = environ.get("PROXY_HEADER_NAME")
    secret_path = environ.get("PROXY_SECRET_PATH")
    scopes = tuple(s for s in environ.get("PROXY_GOOGLE_SCOPES", "").split(",") if s)

    if mode == "header" and not (upstream and header_name and secret_path):
        raise ValueError(
            "header mode needs PROXY_UPSTREAM, PROXY_HEADER_NAME, PROXY_SECRET_PATH"
        )
    if mode == "deanslist" and not secret_path:
        raise ValueError("deanslist mode needs PROXY_SECRET_PATH")
    if mode == "google" and not scopes:
        raise ValueError("google mode needs PROXY_GOOGLE_SCOPES")

    return ProxyConfig(
        mode=mode,
        # the other modes fix their own upstream
        upstream=upstream.rstrip("/") if mode == "header" and upstream else None,
        header_name=header_name,
        secret_path=Path(secret_path) if secret_path else None,
        google_scopes=scopes,
        listen_port=int(environ.get("PROXY_LISTEN_PORT", "8080")),
    )


def google_credentials(scopes: Sequence[str]) -> service_account.Credentials:
    """Sign as the pod's own service account through IAM, with no key file.

    Mirrors the keyless branch of GoogleDirectoryResource.setup_for_execution.
    """
    request = GoogleRequest()
    source, _ = google.auth.default()
    source.refresh(request)  # populates service_account_email
    return service_account.Credentials(
        signer=google.auth.iam.Signer(
            request=request,
            credentials=source,
            service_account_email=source.service_account_email,
        ),
        service_account_email=source.service_account_email,
        # trunk-ignore(bandit/B106): token_uri is a public URL, not a password
        token_uri="https://accounts.google.com/o/oauth2/token",  # noqa: S106
        scopes=list(scopes),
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
    mode = config.mode
    if mode == "header":
        if not (config.upstream and config.header_name and config.secret_path):
            raise ValueError("header mode needs upstream, header_name, secret_path")
        upstream = config.upstream
        header_name = config.header_name
        keys = {"": config.secret_path.read_text().strip()}
    elif mode == "deanslist":
        if not config.secret_path:
            raise ValueError("deanslist mode needs secret_path")
        d = config.secret_path
        subdomain = (d / "subdomain").read_text().strip()
        upstream = f"https://{subdomain}.deanslistsoftware.com"
        header_name = None
        keys = {
            f.name: f.read_text().strip()
            for f in d.iterdir()
            if f.name.isdigit() and f.is_file()
        }
    else:
        if not config.google_scopes:
            raise ValueError("google mode needs google_scopes")
        upstream = GOOGLE_UPSTREAM
        header_name = "Authorization"
        creds = google_credentials(config.google_scopes)
        creds_lock = threading.Lock()
    upstream_netloc = urllib.parse.urlsplit(upstream).netloc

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
            query = parts.query
            if mode == "deanslist":
                key = keys.get(self.headers.get("X-School-Id", ""))
                if key is None:
                    return self._send(400, {}, b"unknown school")
                # longest first, so a key that prefixes another leaves no tail
                secrets = sorted(keys.values(), key=len, reverse=True)
                # the client's own apikey must never reach the upstream
                pairs = [
                    (k, v)
                    for k, v in urllib.parse.parse_qsl(query, keep_blank_values=True)
                    if k.lower() != "apikey"
                ]
                query = urllib.parse.urlencode([*pairs, ("apikey", key)])
            elif mode == "google":
                with creds_lock:
                    if not creds.valid:
                        creds.refresh(GoogleRequest())
                    token = creds.token
                secrets = [token]
                secret_header = f"Bearer {token}"
            else:
                secrets = list(keys.values())
                secret_header = keys[""]

            target = upstream + parts.path
            if query:
                target += "?" + query
            if urllib.parse.urlsplit(target).netloc != upstream_netloc:
                return self._send(400, {}, b"bad request target")

            dropped = {"host", "x-school-id"}
            if header_name:
                dropped.add(header_name.lower())
            headers = {
                k: v
                for k, v in self.headers.items()
                if k.lower() not in HOP_BY_HOP and k.lower() not in dropped
            }
            if header_name:
                headers[header_name] = secret_header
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

            # DeansList carries the key in the URL and may echo it in forms the
            # scrub misses (JSON escapes), so its error bodies are not passed on
            if mode == "deanslist" and not 200 <= resp.status_code < 300:
                return self._send(
                    resp.status_code, {}, f"upstream error {resp.status_code}".encode()
                )

            out_headers = {
                k: scrub(v.encode(), secrets).decode()
                for k, v in resp.headers.items()
                if k.lower() not in DROPPED_RESPONSE_HEADERS
            }
            self._send(resp.status_code, out_headers, scrub(resp.content, secrets))

        def log_message(self, format, *args):  # noqa: A002
            # request lines can carry query-string secrets; log method only
            sys.stderr.write(f"{self.command} -> proxy\n")

    for method in METHODS:
        setattr(Handler, f"do_{method}", Handler._forward)
    return Handler


def serve(config: ProxyConfig) -> None:
    server = ThreadingHTTPServer(
        # trunk-ignore(bandit/B104): must listen on the pod IP; the NetworkPolicy limits ingress to the runner pod
        ("0.0.0.0", config.listen_port),  # noqa: S104
        make_handler(config, requests.Session()),
    )
    server.serve_forever()


if __name__ == "__main__":
    serve(load_config(os.environ))
