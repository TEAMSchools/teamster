"""Cube's REST API: members, compiled SQL, and served rows."""

from __future__ import annotations

import base64
import copy
import hashlib
import hmac
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

TIMEOUT_SECONDS = 120
# Cube answers 10,000 rows unless asked for more.
LOAD_LIMIT = 50000

_LIMIT = re.compile(r"\s+LIMIT\s+\d+\s*$", re.IGNORECASE)


class CubeError(RuntimeError):
    """Cube refused or could not answer a request."""


@dataclass(frozen=True)
class Compiled:
    """SQL Cube would run for a query, with its parameters bound.

    Attributes:
        sql: BigQuery SQL with no trailing `LIMIT`.
        rollups: Rollup tables the SQL reads; empty when it reads the warehouse.
    """

    sql: str
    rollups: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Loaded:
    """Rows Cube served for a query, the way stakeholders get them.

    Attributes:
        rows: One dict per row, keyed by full member name.
        last_refresh: When Cube's cache for the answer was refreshed, if it says.
        rollups: Rollup tables Cube answered from.
        rollup_refreshed: The oldest build time of those rollups; None when Cube
            answered from the warehouse.
        capped: Whether the answer filled the row limit, so rows may be missing.
    """

    rows: list[dict]
    last_refresh: datetime | None = None
    rollups: list[str] = field(default_factory=list)
    rollup_refreshed: datetime | None = None
    capped: bool = False


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def mint_token(secret: str, email: str, now: int, ttl: int = 300) -> str:
    """Return an HS256 JWT whose payload is Cube's security context."""
    head = _b64(
        json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode()
    )
    claims = {"email": email, "iat": now, "exp": now + ttl}
    body = _b64(json.dumps(claims, separators=(",", ":")).encode())
    sig = hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256)
    return f"{head}.{body}.{_b64(sig.digest())}"


def alias(member: str) -> str:
    """Return the column name Cube gives a member in its compiled SQL."""
    return member.replace(".", "__")


def _literal(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int | float):
        return repr(value)
    if isinstance(value, datetime | date):
        return f"'{value.isoformat()}'"
    if isinstance(value, str):
        return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"
    raise CubeError(f"no BigQuery literal for a {type(value).__name__} parameter")


def bind(sql: str, params: list) -> str:
    """Inline each `?` placeholder outside quoted literals with its parameter.

    Raises:
        CubeError: The placeholder and parameter counts differ.
    """
    out, quote, n = [], None, 0
    values = iter(params)
    i = 0
    while i < len(sql):
        ch = sql[i]
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < len(sql):
                out.append(sql[i + 1])
                i += 1
            elif ch == quote:
                quote = None
        elif ch in ("'", '"', "`"):
            quote = ch
            out.append(ch)
        elif ch == "?":
            n += 1
            try:
                out.append(_literal(next(values)))
            except StopIteration:
                raise CubeError(
                    f"SQL has more placeholders than its {len(params)} parameters"
                ) from None
        else:
            out.append(ch)
        i += 1
    if n != len(params):
        raise CubeError(f"SQL has {n} placeholders but {len(params)} parameters")
    return "".join(out)


def _transport_allowed(url: str) -> bool:
    parts = urllib.parse.urlparse(url)
    if parts.scheme == "https":
        return True
    return parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1")


def urlopen_json(method: str, url: str, headers: dict, body: dict | None) -> Any:
    """Send one request and decode its JSON answer."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={**headers, "Content-Type": "application/json"},
    )
    try:
        # trunk-ignore(bandit/B310): the URL is the configured Cube REST endpoint
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        try:
            return json.loads(exc.read())
        except ValueError:
            raise CubeError(f"Cube {method} answered {exc.code}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise CubeError(f"Cube {method} did not answer: {exc}") from None


def _parse_time(text: str | None) -> datetime | None:
    if not text:
        return None
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


class Cube:
    """Cube REST client acting as one viewer.

    Args:
        base_url: The REST base ending `/cubejs-api/v1`; https, or http on
            loopback for a local Cube.
        secret: The API secret tokens are signed with.
        email: The viewer Cube resolves access for; use one with network-wide
            access, so no row-level filter narrows a check.
        fetch: Sends one request; replaced in tests.
        sleep: Waits between polls; replaced in tests.
    """

    def __init__(
        self,
        base_url: str,
        secret: str,
        email: str,
        fetch: Callable[..., Any] = urlopen_json,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not _transport_allowed(base_url):
            raise CubeError(
                f"Cube base URL must be https or loopback http; got {base_url!r}"
            )
        self._base = base_url.rstrip("/")
        self._secret = secret
        self._email = email
        self._fetch = fetch
        self._sleep = sleep

    @property
    def host(self) -> str:
        """The host this client queries, as the result and members files record it."""
        return urllib.parse.urlparse(self._base).hostname or ""

    def _call(self, method: str, path: str, body: dict | None = None) -> Any:
        deadline = time.monotonic() + TIMEOUT_SECONDS
        while True:
            token = mint_token(self._secret, self._email, int(time.time()))
            out = self._fetch(
                method, f"{self._base}{path}", {"Authorization": token}, body
            )
            if not (isinstance(out, dict) and out.get("error") == "Continue wait"):
                if isinstance(out, dict) and out.get("error"):
                    raise CubeError(f"Cube {method} {path}: {out['error']}")
                return out
            if time.monotonic() >= deadline:
                raise CubeError(f"Cube {method} {path} still waiting")
            self._sleep(1)

    def members(self) -> dict[str, dict]:
        """Return every member on Cube's views, keyed by full member name.

        Each value holds `type`, `kind` (`measure` or `dimension`),
        `sql_text`, the member's definition text as `/meta` gives it (empty
        when `/meta` omits it), and `view`, whether it sits on a view.
        """
        out: dict[str, dict] = {}
        for cube in self._call("GET", "/meta").get("cubes", []):
            for kind, key in (("measure", "measures"), ("dimension", "dimensions")):
                for m in cube.get(key, []):
                    out[m["name"]] = {
                        "type": m.get("type"),
                        "kind": kind,
                        "sql_text": m.get("sql") or "",
                        "view": cube.get("type") == "view",
                    }
        return out

    def _compile_once(self, query: dict) -> Compiled:
        q = urllib.parse.quote(json.dumps(query))
        sql = self._call("GET", f"/sql?query={q}")["sql"]
        text, params = sql["sql"]
        rollups = [
            p.get("tableName") or p.get("preAggregationId") or "rollup"
            for p in sql.get("preAggregations") or []
        ]
        return Compiled(_LIMIT.sub("", bind(text, list(params))), rollups)

    def compile(self, query: dict, raw_member: str | None = None) -> Compiled:
        """Return the BigQuery SQL Cube would run for `query`.

        When Cube would answer from a rollup and `raw_member` is given, compiles
        again with a `set` filter on that member, which the rollup lacks, so the
        SQL reads the warehouse.
        """
        compiled = self._compile_once(query)
        if compiled.rollups and raw_member:
            retry = copy.deepcopy(query)
            retry.setdefault("filters", []).append(
                {"member": raw_member, "operator": "set"}
            )
            compiled = self._compile_once(retry)
        return compiled

    def member_fingerprint(self, member: str, kind: str) -> str:
        """Fingerprint the SQL Cube compiles for one member alone.

        A change to the member's own definition, its filters or the joins it
        needs changes the fingerprint; whitespace does not.
        """
        key = "measures" if kind == "measure" else "dimensions"
        sql = self._compile_once({key: [member]}).sql
        return hashlib.sha256(" ".join(sql.split()).encode()).hexdigest()[:16]

    def load(self, query: dict) -> Loaded:
        """Return the rows Cube serves for `query`, rollups included."""
        out = self._call("POST", "/load", {"query": {"limit": LOAD_LIMIT, **query}})
        used = out.get("usedPreAggregations") or {}
        built = [
            datetime.fromtimestamp(v["lastUpdatedAt"] / 1000, tz=UTC)
            for v in used.values()
            if isinstance(v, dict) and v.get("lastUpdatedAt")
        ]
        rows = list(out.get("data", []))
        return Loaded(
            rows=rows,
            capped=len(rows) >= LOAD_LIMIT,
            last_refresh=_parse_time(out.get("lastRefreshTime")),
            rollups=list(used),
            rollup_refreshed=min(built, default=None),
        )
