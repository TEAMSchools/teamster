#!/usr/bin/env python3
# /// script
# requires-python = ">=3.13"
# dependencies = [
#   "mcp>=2.0",
#   "httpx>=0.27",
#   "pyjwt>=2.8",
# ]
# ///
"""MCP server wrapping Cube Cloud's REST data API.

Mints HS256 JWTs per request using CUBE_API_SECRET. The user's Google
Workspace email is the JWT security context; `checkAuth` in [src/cube/cube.js]
resolves it to the caller's access from `dim_staff_cube_access`.

Email resolution (in order):
  1. CUBE_USER_EMAIL env var (override, bypasses cache).
  2. ~/.config/teamster/cube-user-email cache file.
  3. ctx.elicit() prompt — answer is cached for future sessions.
  4. If elicit isn't supported by the client, raise an error directing the
     engineer to set CUBE_USER_EMAIL or write the cache file directly.

Tools:
  meta            - return the Cube data model catalog (cached 1 hour per email)
  load            - run a Cube query (JSON body per the REST API spec)
  sql             - return the SQL Cube would generate, without executing
  dry_run         - validate and normalize a query; pre-aggregation matching
  cubesql         - run a SQL API dialect query over REST
  convert_query   - SQL API query -> REST query object
  graphql_to_json - Cube GraphQL query -> REST query object
"""

import asyncio
import contextlib
import functools
import hashlib
import json
import math
import os
import re
import sys
import time
import uuid
import zoneinfo
from collections.abc import AsyncGenerator, AsyncIterator, Iterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import jwt
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ClientCapabilities, ElicitationCapability
from pydantic import BaseModel, Field

CUBE_REST_URL = os.environ["CUBE_REST_URL"].rstrip("/")
CUBE_API_SECRET = os.environ["CUBE_API_SECRET"]
AUTHKIT_DOMAIN = os.environ.get("AUTHKIT_DOMAIN", "").strip() or None
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").strip() or None
USER_EMAIL_CACHE = Path.home() / ".config" / "teamster" / "cube-user-email"
META_CACHE_DIR = Path.home() / ".cache" / "teamster"
META_CACHE_TTL_SECONDS = 60 * 60
TIMEOUT_SECONDS = 55
TOKEN_TTL_SECONDS = 5 * 60
# All mart date columns are date-grain midnight-UTC; a non-UTC query timezone
# makes Cube's convertTz shift dates-join predicates and day-granularity
# results off by one day (#4298). Default queries to UTC unless the caller
# explicitly asks for another timezone.
DEFAULT_QUERY_TIMEZONE = "UTC"

# Deploy sets SERVER_SHA to the commit; stdio dev runs log "local".
SERVER_SHA = os.environ.get("SERVER_SHA", "").strip() or "local"

TRANSPORT_STDIO = "stdio"
TRANSPORT_HTTP = "http"
VALID_TRANSPORTS = frozenset({TRANSPORT_STDIO, TRANSPORT_HTTP})


class UserEmailPrompt(BaseModel):
    email: str = Field(
        description=(
            "Your Google Workspace email "
            "(e.g. firstlast@apps.teamschools.org). Used as the JWT security "
            "context; Cube resolves your access from it."
        )
    )


class CubeTimeoutError(ToolError):
    """A Cube call passed the tool's deadline. Its own type so the call record
    can tell a timeout from any other `ToolError`."""


class MissingUserEmailError(ToolError):
    """Raised when no email is available and the client can't be prompted."""


def _write_user_email(email: str) -> None:
    USER_EMAIL_CACHE.parent.mkdir(parents=True, exist_ok=True)
    USER_EMAIL_CACHE.write_text(email + "\n", encoding="utf-8")


def _get_oauth_email() -> str:
    access_token = get_access_token()
    if isinstance(access_token, CubeAccessToken) and access_token.email:
        return access_token.email.strip()
    raise MissingUserEmailError(
        "cube MCP: OAuth bearer token missing or has no verified "
        "`email` claim. Check the WorkOS AuthKit JWT template."
    )


async def _get_local_email(ctx: Context) -> str:
    env_override = os.environ.get("CUBE_USER_EMAIL", "").strip()
    if env_override:
        return env_override
    if USER_EMAIL_CACHE.exists():
        cached = USER_EMAIL_CACHE.read_text(encoding="utf-8").strip()
        if cached:
            return cached
    supports_elicit = ctx.session.check_client_capability(
        ClientCapabilities(elicitation=ElicitationCapability())
    )
    if not supports_elicit:
        raise MissingUserEmailError(
            "cube MCP has no user email configured and this client does not "
            "support elicitation. Set the CUBE_USER_EMAIL environment "
            "variable before launching the server, or write the email to "
            f"{USER_EMAIL_CACHE} (one line, no trailing newline)."
        )
    result = await ctx.elicit(
        message=(
            "cube MCP needs your Google Workspace email to set the JWT "
            f"security context. Will be cached at {USER_EMAIL_CACHE} for "
            "future sessions."
        ),
        schema=UserEmailPrompt,
    )
    if result.action != "accept" or not result.data:
        raise MissingUserEmailError(
            "cube MCP: email required for security context. Set the "
            "CUBE_USER_EMAIL environment variable or write it to the cache file."
        )
    email = result.data.email.strip()
    _write_user_email(email)
    return email


async def _get_user_email(ctx: Context) -> str:
    if AUTHKIT_DOMAIN:
        return _get_oauth_email()
    return await _get_local_email(ctx)


_TOKEN_REFRESH_BUFFER_SECONDS = 30
_token_cache: dict[str, tuple[str, int]] = {}


def _mint_token(email: str) -> str:
    now = int(time.time())
    cached = _token_cache.get(email)
    if cached and cached[1] - now > _TOKEN_REFRESH_BUFFER_SECONDS:
        return cached[0]
    exp = now + TOKEN_TTL_SECONDS
    # `iat` is required by cube.js's `jwt.verify(..., { maxAge: "12h" })` —
    # PyJWT does not add it automatically. `exp` alone is not enough: maxAge
    # derives its cutoff from `iat`, not `exp`, so a token minted without it
    # would fail `checkAuth` with "iat required when maxAge is specified".
    token = jwt.encode(
        {"email": email, "iat": now, "exp": exp}, CUBE_API_SECRET, algorithm="HS256"
    )
    _token_cache[email] = (token, exp)
    return token


class CubeAccessToken(AccessToken):
    """AccessToken with the verified Workspace email attached."""

    email: str


class JWKSTokenVerifier:
    """Verifies AuthKit-issued JWTs against the WorkOS AuthKit JWKS."""

    def __init__(self, authkit_domain: str) -> None:
        self._issuer = f"https://{authkit_domain}"
        self._jwks_client = jwt.PyJWKClient(
            f"{self._issuer}/oauth2/jwks",
            cache_keys=True,
            max_cached_keys=16,
            lifespan=3600,
        )

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            signing_key = self._jwks_client.get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                issuer=self._issuer,
                # aud not included in AuthKit access tokens by default;
                # token-to-resource binding is enforced via RFC 8707 resource
                # indicator configured in WorkOS Connect → Configuration.
                options={"verify_aud": False},
            )
        except jwt.PyJWTError:
            return None
        email = claims.get("email")
        if not isinstance(email, str) or not email:
            return None
        return CubeAccessToken(
            token=token,
            client_id=claims.get("sub", email),
            scopes=[],
            expires_at=claims.get("exp"),
            email=email,
        )


# mcp SDK 2.0 fixed the bug where stateless_http=True re-entered a `lifespan=`
# context manager on every HTTP request (streamable_http_manager now enters it
# once for the manager's lifetime and reuses that state across requests), so
# it's now safe to manage the httpx client's shutdown here instead of leaving
# it as a bare module-level global with no `aclose()`.
client: httpx.AsyncClient | None = None


@asynccontextmanager
async def _lifespan(_server: "MCPServer[None]") -> AsyncIterator[None]:
    global client
    client = httpx.AsyncClient(
        base_url=CUBE_REST_URL,
        headers={"Content-Type": "application/json"},
        timeout=TIMEOUT_SECONDS,
    )
    try:
        yield
    finally:
        await client.aclose()
        client = None


_mcpserver_kwargs: dict[str, Any] = {}
if AUTHKIT_DOMAIN and PUBLIC_URL:
    _mcpserver_kwargs["token_verifier"] = JWKSTokenVerifier(AUTHKIT_DOMAIN)
    _mcpserver_kwargs["auth"] = AuthSettings(
        issuer_url=f"https://{AUTHKIT_DOMAIN}",  # type: ignore[arg-type]
        resource_server_url=PUBLIC_URL,  # type: ignore[arg-type]
    )

mcp = MCPServer(
    "cube",
    instructions=(
        "Query the Cube semantic layer (KIPP TEAM & Family metrics, dimensions, "
        "and views) via Cube Cloud's REST API. Start with the `meta` tool to "
        "discover views, then build a query and call `load` to execute (or "
        "`sql` to inspect the compiled SQL, `dry_run` to check pre-aggregation "
        "matching). `cubesql` runs SQL API queries; `convert_query` and "
        "`graphql_to_json` turn SQL or GraphQL into a `load` query object. The "
        "load-bearing query-construction guidance — member naming, filter "
        "operators, date handling, the academic-year convention, and PII "
        "handling — lives in the individual tool descriptions, which reach the "
        "model reliably "
        "on every surface (unlike this instructions block, which some clients "
        "drop or truncate)."
    ),
    lifespan=_lifespan,
    **_mcpserver_kwargs,
)


async def _request(
    method: str,
    path: str,
    *,
    email: str,
    poll: bool = False,
    raw: bool = False,
    **kwargs: Any,
) -> Any:
    """Send one authenticated Cube request. `raw=True` returns the body text
    unparsed (for `/cubesql`'s newline-delimited JSON) and leaves polling to
    the caller."""
    if client is None:
        raise RuntimeError("_request called before the server lifespan started")
    call = _current_call.get()
    headers = {"Authorization": _mint_token(email)}
    if call is not None:
        # Cube stamps this onto the BigQuery job as the `cube_request_id`
        # label, which joins a call record to its job's cost and SQL.
        headers["x-request-id"] = call.cube_request_id
    started = time.monotonic()
    try:
        # One budget for the whole call, polling included: httpx's timeout is
        # per read, so a slow stream or a late retry could otherwise pass 60s.
        try:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                while True:
                    response = await client.request(
                        method, path, headers=headers, **kwargs
                    )
                    if response.status_code >= 400:
                        if call is not None:
                            call.http_status = response.status_code
                        raise ToolError(
                            f"Cube {method} {path} {response.status_code}: "
                            f"{response.text}"
                        )
                    if raw:
                        return response.text
                    body = response.json()
                    if (
                        poll
                        and isinstance(body, dict)
                        and body.get("error") == "Continue wait"
                    ):
                        await asyncio.sleep(1)
                        continue
                    return body
        except TimeoutError:
            raise CubeTimeoutError(_deadline_message(method, path, poll)) from None
    finally:
        if call is not None:
            # Time in Cube requests only: a cached `meta` logs 0, and
            # elicitation and polling sleeps outside `_request` do not count.
            call.latency_ms += (time.monotonic() - started) * 1000


def _deadline_message(method: str, path: str, poll: bool) -> str:
    message = f"Cube {method} {path} did not complete within {TIMEOUT_SECONDS}s"
    return message + " ('Continue wait' polling)" if poll else message


def _with_default_timezone(query: dict[str, Any]) -> dict[str, Any]:
    """Return the query with timezone defaulted to UTC when the caller omits
    it, so a deployment-level CUBEJS_DEFAULT_TIMEZONE can't silently shift
    date-grain results (#4298). Caller-provided timezones pass through."""
    if query.get("timezone"):
        return query
    return {**query, "timezone": DEFAULT_QUERY_TIMEZONE}


# Call record: 2 JSON lines per tool call, written to stderr for Cloud Logging.
# The call line holds no free text, so it is safe to keep long. The text line
# holds what staff typed and what Cube echoed back, and is kept for 30 days.
# Design and the sinks that route them to BigQuery: Refs #5613.
CALL_RECORD_TEXT_LIMIT = 10_000


def _clip(text: str | None) -> str | None:
    """Cut a text field so 1 record stays far under Cloud Logging's 256 KB
    entry limit."""
    if text is None:
        return None
    return text[:CALL_RECORD_TEXT_LIMIT]


def _resolve_session_id(raw: str | None) -> tuple[str, bool]:
    """Return `(session_id, minted)`. A value that is not a UUID is replaced
    and never echoed, so free text a model passes here never reaches the log."""
    with contextlib.suppress(ValueError):
        return str(uuid.UUID((raw or "").strip())), False
    return str(uuid.uuid4()), True


def _filter_members(filters: Any) -> Iterator[str]:
    """Yield the member of every filter, walking nested `and`/`or` groups.
    Filter values are never read."""
    if not isinstance(filters, list):
        return
    for item in filters:
        if not isinstance(item, dict):
            continue
        for group in ("and", "or"):
            yield from _filter_members(item.get(group))
        member = item.get("member") or item.get("dimension")
        if isinstance(member, str):
            yield member


def _members_referenced(query: dict[str, Any]) -> list[str]:
    """Every member a Cube query names, sorted and unique. Names only."""
    members: set[str] = set()
    # Cube rejects a non-list member field, but its call still needs a record:
    # skip the field rather than iterate a string or raise on a number.
    for key in ("measures", "dimensions", "segments"):
        values = query.get(key)
        if isinstance(values, list):
            members.update(m for m in values if isinstance(m, str))
    time_dimensions = query.get("timeDimensions")
    for time_dimension in time_dimensions if isinstance(time_dimensions, list) else []:
        if isinstance(time_dimension, dict) and isinstance(
            time_dimension.get("dimension"), str
        ):
            members.add(time_dimension["dimension"])
    members.update(_filter_members(query.get("filters")))
    order = query.get("order")
    if isinstance(order, dict):
        members.update(k for k in order if isinstance(k, str))
    elif isinstance(order, list):
        members.update(
            pair[0]
            for pair in order
            if isinstance(pair, (list, tuple)) and pair and isinstance(pair[0], str)
        )
    # Names only: a free string in a member slot can embed a literal.
    return sorted(m for m in members if _MEMBER_NAME.fullmatch(m))


def _views_referenced(members: list[str]) -> list[str]:
    return sorted({m.split(".", 1)[0] for m in members})


def _load_summary(payload: dict[str, Any]) -> dict[str, Any]:
    """Pull the pre-aggregation and size fields out of a `/v1/load` response.
    A multi-query response (`results`) is summarized across its parts: served
    by a pre-aggregation only if every part was, refreshed as of its stalest
    part. Rows are counted, never copied."""
    results = payload.get("results")
    parts = (
        [r for r in results if isinstance(r, dict)]
        if isinstance(results, list)
        else [payload]
    )
    externals = [p["external"] for p in parts if isinstance(p.get("external"), bool)]
    used: set[str] = set()
    for part in parts:
        entries = part.get("usedPreAggregations")
        if not isinstance(entries, dict):
            continue
        for table_name, info in entries.items():
            # The id is stable; the table name carries a hash that changes on
            # every rebuild.
            pre_aggregation_id = (
                info.get("preAggregationId") if isinstance(info, dict) else None
            )
            used.add(
                pre_aggregation_id
                if isinstance(pre_aggregation_id, str)
                else table_name
            )
    refresh_times = [
        p["lastRefreshTime"] for p in parts if isinstance(p.get("lastRefreshTime"), str)
    ]
    row_sets = [
        rows for p in parts if (rows := _result_rows(p.get("data"))) is not None
    ]
    return {
        "external": all(externals) if externals else None,
        "used_pre_aggregations": sorted(used),
        "last_refresh_time": min(refresh_times) if refresh_times else None,
        # Every `responseFormat`: compact and columnar `data` is a dict.
        # None when no part carries recognizable data.
        "row_count": (sum(len(rows) for rows in row_sets) if row_sets else None),
    }


CALL_RECORD_EVENT = "cube_mcp_call"
CALL_TEXT_EVENT = "cube_mcp_call_text"
# The only keys each line may carry, in order. A test pins the logged keys to
# these tuples, so widening a payload is a deliberate edit here, matched in the
# dbt staging model's contract.
CALL_RECORD_FIELDS: tuple[str, ...] = (
    "cube_request_id",
    "ts",
    "tool",
    "session_id",
    "session_id_minted",
    "email",
    "client",
    "has_question",
    "views_referenced",
    "members_referenced",
    "query_shape",
    "outcome",
    "error_type",
    "external",
    "used_pre_aggregations",
    "last_refresh_time",
    "row_count",
    "response_bytes",
    "latency_ms",
    "server_sha",
)
CALL_TEXT_FIELDS: tuple[str, ...] = (
    "cube_request_id",
    "ts",
    "tool",
    "session_id",
    "question",
    "assumptions",
    "query_json",
    "error_message",
)


def _response_bytes(result: Any) -> int | None:
    """Approximate size of the payload the tool returns: its `json.dumps`
    length. `None` when it cannot be serialized, so recording never fails a
    call."""
    try:
        return len(json.dumps(result, default=str).encode("utf-8"))
    except Exception:
        return None


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _client_user_agent(ctx: Context) -> str | None:
    """The calling client's User-Agent, or None on stdio or outside a request."""
    with contextlib.suppress(Exception):
        headers = ctx.headers
        value = headers.get("user-agent") if headers is not None else None
        if isinstance(value, str):
            return value
    return None


MASKED_VALUE = "[masked]"
MASKED_KEYS = "[masked_keys]"


def _pii_free_members(email: str | None) -> frozenset[str]:
    """Members the in-memory full catalog tags `contains_pii: false`. Never
    fetches `/meta` and never raises: with no fresh catalog, nothing is trusted,
    so every filter value is masked."""
    try:
        if email is None:
            return frozenset()
        # Memory only: the logging path never reads the cache file, so an
        # expired catalog costs no disk read per call.
        hit = _meta_memory_cache.get((email, "all"))
        if hit is None or hit[0] <= int(time.time()):
            return frozenset()
        catalog = hit[1]
        if not isinstance(catalog, dict):
            return frozenset()
        free: set[str] = set()
        for cube in catalog.get("cubes") or []:
            for kind in ("measures", "dimensions", "segments"):
                for member in cube.get(kind) or []:
                    meta = member.get("meta")
                    # Only a boolean False is a clearance: "false" or 0 stays masked.
                    if (
                        isinstance(meta, dict)
                        and meta.get("contains_pii", meta.get("containsPii")) is False
                    ):
                        free.add(member["name"])
        return frozenset(free)
    except Exception:
        return frozenset()


_VIEW_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_MEMBER_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z0-9_]+){1,2}$")
_FILTER_OPERATORS = frozenset(
    {
        "equals",
        "notEquals",
        "in",
        "notIn",
        "contains",
        "notContains",
        "startsWith",
        "notStartsWith",
        "endsWith",
        "notEndsWith",
        "gt",
        "gte",
        "lt",
        "lte",
        "set",
        "notSet",
        "inDateRange",
        "notInDateRange",
        "onTheDate",
        "beforeDate",
        "beforeOrOnDate",
        "afterDate",
        "afterOrOnDate",
        "measureFilter",
    }
)
_GRANULARITIES = frozenset(
    {"second", "minute", "hour", "day", "week", "month", "quarter", "year"}
)
_RESPONSE_FORMATS = frozenset({"default", "compact", "columnar"})
_CACHE_MODES = frozenset(
    {"stale-if-slow", "stale-while-revalidate", "must-revalidate", "no-cache"}
)
# A longer `values` list is logged as a count. This bounds how many values are
# logged, not their bytes: a few very long strings still pass.
_MAX_LOGGED_VALUES = 100
# Cloud Logging drops an entry over 256 KB, and the loss is silent. A shape this
# large is logged fully masked instead.
_MAX_QUERY_SHAPE_CHARS = 50_000


@functools.cache
def _timezones() -> frozenset[str]:
    return frozenset(zoneinfo.available_timezones())


# Every slot below keeps a value only when it has a fixed shape or vocabulary:
# the long-lived line gives up detail rather than risk a literal. The 30-day
# text line keeps the raw query for diagnostics.


def _mask_values(values: Any) -> Any:
    if isinstance(values, list):
        return [MASKED_VALUE] * len(values)
    return MASKED_VALUE


def _name_or_masked(value: Any) -> Any:
    if isinstance(value, str) and _MEMBER_NAME.fullmatch(value):
        return value
    return MASKED_VALUE


def _choice_or_masked(value: Any, choices: frozenset[str]) -> Any:
    if isinstance(value, str) and value in choices:
        return value
    return MASKED_VALUE


def _members_or_masked(value: Any) -> Any:
    """A member list keeps well-formed names; a member-expression object or a
    free string can embed a literal, so any other entry is replaced."""
    if not isinstance(value, list):
        return MASKED_VALUE
    return [_name_or_masked(entry) for entry in value]


def _order_or_masked(value: Any) -> Any:
    directions = ("asc", "desc")
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        dropped = 0
        for key, item in value.items():
            if isinstance(key, str) and _MEMBER_NAME.fullmatch(key):
                out[key] = item if item in directions else MASKED_VALUE
            else:
                dropped += 1
        if dropped:
            out[MASKED_KEYS] = dropped
        return out
    if isinstance(value, list):
        return [
            entry
            if isinstance(entry, list)
            and len(entry) == 2
            and isinstance(entry[0], str)
            and _MEMBER_NAME.fullmatch(entry[0])
            and entry[1] in directions
            else MASKED_VALUE
            for entry in value
        ]
    return MASKED_VALUE


def _int_or_masked(value: Any) -> Any:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return MASKED_VALUE


def _bool_or_masked(value: Any) -> Any:
    return value if isinstance(value, bool) else MASKED_VALUE


def _cleared(names: list[Any], keep: frozenset[str]) -> bool:
    """True when the node names at least one member and every one it names is a
    well-formed string the catalog tags `contains_pii: false`."""
    return bool(names) and all(
        isinstance(name, str) and _MEMBER_NAME.fullmatch(name) and name in keep
        for name in names
    )


_SCALARS = (str, int, float, bool, type(None))


def _is_scalar(value: Any) -> bool:
    if isinstance(value, float) and not math.isfinite(value):
        return False
    return isinstance(value, _SCALARS)


def _cleared_values(values: Any) -> Any:
    if not isinstance(values, list):
        return MASKED_VALUE
    return [v if _is_scalar(v) else MASKED_VALUE for v in values]


def _date_range_or_masked(value: Any) -> Any:
    if isinstance(value, str):
        return value
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return value
    return MASKED_VALUE


def _compare_range_or_masked(value: Any) -> Any:
    if isinstance(value, list) and all(
        isinstance(v, str)
        or (isinstance(v, list) and all(isinstance(w, str) for w in v))
        for v in value
    ):
        return value
    return MASKED_VALUE


def _mask_filter(node: Any, keep: frozenset[str]) -> Any:
    """Allowlist a filter node: `member`/`dimension` names, `operator`,
    `and`/`or` and tag-cleared `values` survive; other keys are dropped and
    counted."""
    if not isinstance(node, dict):
        return MASKED_VALUE
    cleared = _cleared([node[k] for k in ("member", "dimension") if k in node], keep)
    out: dict[str, Any] = {}
    dropped = 0
    for key, value in node.items():
        if key in ("and", "or"):
            out[key] = (
                [_mask_filter(child, keep) for child in value]
                if isinstance(value, list)
                else MASKED_VALUE
            )
        elif key in ("member", "dimension"):
            out[key] = _name_or_masked(value)
        elif key == "operator":
            out[key] = _choice_or_masked(value, _FILTER_OPERATORS)
        elif key == "values":
            if isinstance(value, list) and len(value) > _MAX_LOGGED_VALUES:
                out[key] = f"[{len(value)} values]"
            else:
                out[key] = _cleared_values(value) if cleared else _mask_values(value)
        else:
            dropped += 1
    if dropped:
        out[MASKED_KEYS] = dropped
    return out


def _mask_time_dimension(entry: Any, keep: frozenset[str]) -> Any:
    if not isinstance(entry, dict):
        return MASKED_VALUE
    cleared = _cleared([entry.get("dimension")], keep)
    out: dict[str, Any] = {}
    dropped = 0
    for key, value in entry.items():
        if key == "dimension":
            out[key] = _name_or_masked(value)
        elif key == "granularity":
            out[key] = _choice_or_masked(value, _GRANULARITIES)
        elif key == "dateRange":
            out[key] = _date_range_or_masked(value) if cleared else MASKED_VALUE
        elif key == "compareDateRange":
            out[key] = _compare_range_or_masked(value) if cleared else MASKED_VALUE
        else:
            dropped += 1
    if dropped:
        out[MASKED_KEYS] = dropped
    return out


def _query_shape(query: dict[str, Any] | None, keep: frozenset[str]) -> str | None:
    """The query as JSON for the long-lived line, built from an allowlist of
    Cube query keys and value shapes. Filter values and date ranges survive only
    for members Cube's catalog clears; unlisted keys are dropped and counted.
    Never raises: on a failure it returns a fully masked shape."""
    if query is None:
        return None
    try:
        if not isinstance(query, dict):
            return json.dumps(MASKED_VALUE)
        shape: dict[str, Any] = {}
        dropped = 0
        for key, value in query.items():
            if key in ("measures", "dimensions", "segments"):
                shape[key] = _members_or_masked(value)
            elif key == "order":
                shape[key] = _order_or_masked(value)
            elif key in ("limit", "offset"):
                shape[key] = _int_or_masked(value)
            elif key in ("total", "ungrouped", "renewQuery"):
                shape[key] = _bool_or_masked(value)
            elif key == "timezone":
                shape[key] = _choice_or_masked(value, _timezones())
            elif key == "responseFormat":
                shape[key] = _choice_or_masked(value, _RESPONSE_FORMATS)
            elif key == "cacheMode":
                shape[key] = _choice_or_masked(value, _CACHE_MODES)
            elif key == "filters":
                shape[key] = (
                    [_mask_filter(f, keep) for f in value]
                    if isinstance(value, list)
                    else MASKED_VALUE
                )
            elif key == "timeDimensions":
                shape[key] = (
                    [_mask_time_dimension(e, keep) for e in value]
                    if isinstance(value, list)
                    else MASKED_VALUE
                )
            else:
                dropped += 1
        if dropped:
            shape[MASKED_KEYS] = dropped
        shape_json = json.dumps(shape, sort_keys=True, default=str, allow_nan=False)
        if len(shape_json) > _MAX_QUERY_SHAPE_CHARS:
            return json.dumps({"query_shape": MASKED_VALUE})
        return shape_json
    except Exception:
        return json.dumps({"query_shape": MASKED_VALUE})


@dataclass
class _CallRecord:
    """What 1 tool call did. Never holds response rows: `result` is read for
    counts and pre-aggregation fields only, in `call_row()`."""

    tool: str
    session_id: str
    session_id_minted: bool
    question: str | None = None
    assumptions: str | None = None
    query: dict[str, Any] | None = None
    query_text: str | None = None
    views: list[str] | None = None
    cube_request_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    ts: str = field(default_factory=_utc_now)
    email: str | None = None
    client: str | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    error_type: str | None = None
    http_status: int | None = None
    response_bytes: int | None = None
    latency_ms: float = 0.0

    def call_row(self) -> dict[str, Any]:
        """The long-lived line: no free text. Empty arrays become null,
        because the BigQuery sink cannot type a column from an empty array."""
        members = _members_referenced(self.query) if self.query is not None else []
        views = (
            _views_referenced(members)
            if self.query is not None
            else sorted(
                v
                for v in self.views or []
                if isinstance(v, str) and _VIEW_NAME.fullmatch(v)
            )
        )
        summary: dict[str, Any] = (
            _load_summary(self.result)
            if self.tool in ("load", "cubesql") and self.result is not None
            else {}
        )
        if self.error is not None:
            outcome = "error"
        elif (
            self.tool == "load"
            and self.result is not None
            and self.query is not None
            and _is_empty_load(self.result, self.query)
        ):
            outcome = "empty"
        elif self.tool == "cubesql" and summary.get("row_count") == 0:
            outcome = "empty"
        else:
            outcome = "ok"
        row = {
            "cube_request_id": self.cube_request_id,
            "ts": self.ts,
            "tool": self.tool,
            "session_id": self.session_id,
            "session_id_minted": self.session_id_minted,
            "email": self.email,
            "client": _clip(self.client),
            "has_question": bool(self.question and self.question.strip()),
            "views_referenced": views or None,
            "members_referenced": members or None,
            "query_shape": _query_shape(self.query, _pii_free_members(self.email)),
            "outcome": outcome,
            "error_type": self.error_type,
            "external": summary.get("external"),
            "used_pre_aggregations": summary.get("used_pre_aggregations") or None,
            "last_refresh_time": summary.get("last_refresh_time"),
            "row_count": summary.get("row_count"),
            "response_bytes": self.response_bytes,
            "latency_ms": round(self.latency_ms),
            "server_sha": SERVER_SHA,
        }
        return {key: row[key] for key in CALL_RECORD_FIELDS}

    def text_row(self) -> dict[str, Any]:
        """The 30-day line: what staff typed and what Cube echoed back."""
        if self.query_text is not None:
            query_json = _clip(self.query_text)
        elif self.query is not None:
            query_json = _clip(
                json.dumps(self.query, sort_keys=True, default=str, ensure_ascii=False)
            )
        else:
            query_json = None
        row = {
            "cube_request_id": self.cube_request_id,
            "ts": self.ts,
            "tool": self.tool,
            "session_id": self.session_id,
            "question": _clip(self.question),
            "assumptions": _clip(self.assumptions),
            "query_json": query_json,
            "error_message": _clip(self.error),
        }
        return {key: row[key] for key in CALL_TEXT_FIELDS}


def _emit_call_record(record: _CallRecord) -> None:
    """Write the call line, then the text line, to stderr as JSON lines. Cloud
    Run ships them to Cloud Logging as `jsonPayload`; stdout is the MCP
    transport in stdio mode. Cloud Run moves `severity` onto the log entry
    itself. Each line fails on its own, and a failure never reaches the tool's
    caller."""

    def write(event: str, row: dict[str, Any]) -> None:
        line = {"event": event, "severity": "INFO", **row}
        print(
            json.dumps(line, default=str, ensure_ascii=False),
            file=sys.stderr,
            flush=True,
        )

    try:
        call_row = record.call_row()
    except Exception as exc:
        # Keep a row for the join with the text line. Every key is in
        # CALL_RECORD_FIELDS with the type the full line gives it.
        call_row = {
            "cube_request_id": record.cube_request_id,
            "ts": record.ts,
            "tool": record.tool,
            "session_id": record.session_id,
            "outcome": "log_error",
            "error_type": type(exc).__name__,
            "server_sha": SERVER_SHA,
        }
    with contextlib.suppress(Exception):
        write(CALL_RECORD_EVENT, call_row)
    with contextlib.suppress(Exception):
        write(CALL_TEXT_EVENT, record.text_row())


# The record of the tool call in progress, so `_request` can tag Cube requests
# with its id and add its latency without threading it through every helper.
_current_call: ContextVar[_CallRecord | None] = ContextVar(
    "_current_call", default=None
)


@asynccontextmanager
async def _recorded(
    ctx: Context,
    tool: str,
    *,
    session_id: str | None,
    question: str | None = None,
    assumptions: str | None = None,
    query: dict[str, Any] | None = None,
    views: list[str] | None = None,
) -> AsyncGenerator[_CallRecord]:
    """Record 1 tool call: yield its `_CallRecord`, then write it on the way
    out, success or failure. An exception is noted and re-raised unchanged."""
    resolved_session_id, minted = _resolve_session_id(session_id)
    record = _CallRecord(
        tool=tool,
        session_id=resolved_session_id,
        session_id_minted=minted,
        question=question,
        assumptions=assumptions,
        query=query,
        views=views,
        client=_client_user_agent(ctx),
    )
    token = _current_call.set(record)
    try:
        yield record
    except BaseException as exc:
        # A client disconnect or client-side timeout cancels the call with a
        # message that embeds a memory address; a fixed one keeps it countable.
        if isinstance(exc, asyncio.CancelledError):
            record.error = "cancelled"
            record.error_type = "CancelledError"
        else:
            record.error = str(exc) or type(exc).__name__
            record.error_type = type(exc).__name__
            if record.http_status is not None:
                record.error_type += f":{record.http_status}"
        raise
    finally:
        _current_call.reset(token)
        _emit_call_record(record)


EMPTY_RESULT_NOTE = (
    "Empty result: no rows, or one row of null or zero measures. The data may "
    "not exist for this slice, or your access may not include it. Before "
    "concluding it does not exist, re-run without the narrowing filter, grouped "
    "by region or school, and check the filter values against the values the "
    "member's `meta` description lists. If `sql` on the same query object "
    "(`convert_query` turns SQL into one) shows `rlsAccessDenied`, your access "
    "excludes it."
)


def _groups_rows(query: dict[str, Any]) -> bool:
    """True when the query groups by a dimension or a time-dimension grain, or
    returns raw records (`ungrouped`). Otherwise Cube answers an empty slice
    with 1 row of null measures (a plain count may come back as 0), not with
    `data: []`."""
    if query.get("dimensions") or query.get("ungrouped"):
        return True
    return any(
        isinstance(t, dict) and t.get("granularity")
        for t in query.get("timeDimensions") or []
    )


def _is_null_or_zero(value: Any) -> bool:
    if value is None:
        return True
    try:
        return float(value) == 0
    except (TypeError, ValueError):
        return False


def _result_rows(data: Any) -> list[Any] | None:
    """Rows of a `/load` `data` payload in any `responseFormat`: a list of
    row objects (`default`), `{members, dataset}` (`compact`), or
    `{members, columns}` with one array per member (`columnar`). None when
    `data` is none of these."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        if isinstance(data.get("dataset"), list):
            return data["dataset"]
        if isinstance(data.get("columns"), list):
            # Not strict: a malformed payload must still reach the caller,
            # not fail the tool over this note.
            return list(zip(*data["columns"], strict=False))
    return None


def _is_empty_result(payload: dict[str, Any], query: dict[str, Any]) -> bool:
    """No rows, or, for a `query` with no grouping, the single
    all-null-or-zero row Cube returns for an empty slice instead."""
    rows = _result_rows(payload.get("data"))
    return rows is not None and (
        not rows
        or (
            len(rows) == 1
            and not _groups_rows(query)
            and all(
                _is_null_or_zero(v)
                for v in (rows[0].values() if isinstance(rows[0], dict) else rows[0])
            )
        )
    )


def _is_empty_load(payload: dict[str, Any], query: dict[str, Any]) -> bool:
    """The call record's empty test: a multi-query response (`results`, e.g.
    compareDateRange) is empty only when every part is."""
    results = payload.get("results")
    if isinstance(results, list):
        return all(
            _is_empty_result(part, query) for part in results if isinstance(part, dict)
        )
    return _is_empty_result(payload, query)


def _with_empty_result_note(
    payload: dict[str, Any], query: dict[str, Any]
) -> dict[str, Any]:
    """Add a note to an empty load result, so a zero is not read as "no data
    exists". Empty is what `_is_empty_result` says. A multi-query response
    (`results`, e.g. compareDateRange) gets the note on each empty result. Any
    other payload (rows, errors, no data key) is returned unchanged."""
    if _is_empty_result(payload, query):
        return {**payload, "note": EMPTY_RESULT_NOTE}
    results = payload.get("results")
    if isinstance(results, list):
        return {
            **payload,
            "results": [
                _with_empty_result_note(r, query) if isinstance(r, dict) else r
                for r in results
            ],
        }
    return payload


def _meta_scope_key(views: list[str] | None) -> str:
    """Distinguish a filtered fetch from the full `/meta` catalog in the cache
    key — a filtered call must never read or write the full catalog's cache
    entry, or another view-set's."""
    if not views:
        return "all"
    return "views:" + ",".join(sorted(views))


def _meta_cache_path(email: str, scope: str) -> Path:
    digest = hashlib.sha256(f"{email}:{scope}".encode("utf-8")).hexdigest()[:16]
    return META_CACHE_DIR / f"cube-meta-{digest}.json"


_meta_memory_cache: dict[tuple[str, str], tuple[int, dict[str, Any]]] = {}


def _read_meta_cache(
    email: str, scope: str, force_refresh: bool
) -> dict[str, Any] | None:
    """Return a cached payload for (email, scope) if fresh, else None. Checks
    the in-memory cache first, then falls back to disk (surviving process
    restarts) — writing back through the disk hit to warm the memory cache."""
    now = int(time.time())
    if not force_refresh:
        memory_hit = _meta_memory_cache.get((email, scope))
        if memory_hit and memory_hit[0] > now:
            return memory_hit[1]
    cache_path = _meta_cache_path(email, scope)
    if not force_refresh and cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            expires_at = int(cached.get("expires_at", 0))
        except (json.JSONDecodeError, TypeError, ValueError):
            # Corrupt cache file — drop it so subsequent runs don't keep failing.
            cache_path.unlink(missing_ok=True)
        else:
            if expires_at > now and "payload" in cached:
                _meta_memory_cache[(email, scope)] = (expires_at, cached["payload"])
                return cached["payload"]
    return None


def _write_meta_cache(email: str, scope: str, payload: dict[str, Any]) -> None:
    expires_at = int(time.time()) + META_CACHE_TTL_SECONDS
    _meta_memory_cache[(email, scope)] = (expires_at, payload)
    cache_path = _meta_cache_path(email, scope)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    # Atomic write: avoid corruption if two concurrent meta() calls race.
    tmp_path = cache_path.with_suffix(f".tmp.{os.getpid()}")
    tmp_path.write_text(
        json.dumps({"expires_at": expires_at, "payload": payload}),
        encoding="utf-8",
    )
    os.replace(tmp_path, cache_path)


async def _fetch_full_meta(email: str, force_refresh: bool) -> dict[str, Any]:
    """Fetch (or serve from cache) the full `/meta` catalog for `email`. A
    private helper — not the `meta` tool itself — so the filtered-view path
    below can reuse it without resolving the caller's email or hitting
    `/meta` twice."""
    cached = _read_meta_cache(email, "all", force_refresh)
    if cached is not None:
        return cached
    payload = await _request("GET", "/meta", email=email)
    _write_meta_cache(email, "all", payload)
    return payload


async def _meta_payload(
    email: str, views: list[str] | None, force_refresh: bool
) -> dict[str, Any]:
    """The `meta` catalog for `email`, filtered to `views` when given, served
    from cache when fresh."""
    scope = _meta_scope_key(views)
    if scope == "all":
        return await _fetch_full_meta(email, force_refresh)

    cached = _read_meta_cache(email, scope, force_refresh)
    if cached is not None:
        return cached
    full_payload = await _fetch_full_meta(email, force_refresh)
    wanted = set(views or [])
    payload = {
        **full_payload,
        "cubes": [
            dict(c) for c in full_payload.get("cubes", []) if c.get("name") in wanted
        ],
    }
    _write_meta_cache(email, scope, payload)
    return payload


@mcp.tool()
async def meta(
    ctx: Context,
    views: list[str] | None = None,
    force_refresh: bool = False,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Discover available KIPP TEAM & Family data: students, attendance, grades,
    assessments, enrollment, demographics, staff, schools, regions, terms.
    Returns the catalog of views, measures, and dimensions queryable via `load`
    or `sql`.

    Call with no arguments first to discover which views exist — analyst-facing
    surfaces are views (e.g. `student_attendance_enrollment_daily_view`,
    `student_attendance_enrollment_periods_view`, `student_assessment_scores_view`; staff
    is split into `staff_directory` and `staff_pii` by access tier). Once you
    know the view(s) you need, pass
    `views` to get back just their measures and dimensions — a fraction of the
    full catalog's size, filtered client-side from the same underlying `/meta`
    fetch (Cube's REST API doesn't take a filter param, and its separate
    `/entities` endpoints need a differently scoped token this server doesn't
    mint) — so it avoids exceeding a response size budget on large models
    without any extra round trip once the full catalog is cached.

    Two views can cover one domain at different grains. Attendance splits this
    way: `student_attendance_enrollment_daily_view` answers day-level questions (was a student
    absent on a date, calendar heatmaps, day-of-week patterns), while
    `student_attendance_enrollment_periods_view` answers rates as of a period (chronic
    absence, ADA tier, truancy) via its `period_type` dimension. Pick by whether
    the question is about a day or about a period, and do not add an anchor
    filter to either — neither view needs one.

    Enrollment lives on those same two views — there is no separate
    enrollment view. `student_attendance_enrollment_daily_view.count_students` counts distinct students
    over whatever slice is queried, so it answers ever-enrolled over a range and
    point-in-time on a single date, depending only on how you filter
    `dates_date_day`. It needs no anchor: the fact carries a row for every
    calendar day a student was enrolled, break days included, so any date
    resolves for every school. `student_attendance_enrollment_periods_view.count_students` counts
    students served during a period, which is a different question from
    enrolled on its last day — for the latter, pin the date on
    `student_attendance_enrollment_daily_view`.

    Access is default-deny: an empty catalog (`cubes: []`) means no
    `dim_staff_cube_access` row for the email, a `none` scope on that axis, or
    `resolveAccess` failing closed — not a missing model.

    Grain/scope: each measure's description states any scope it must stay within
    to remain meaningful. Some measures recompute at any query grain but are only
    meaningful pooled within a comparable scope (e.g. one assessment source);
    coarsening past that silently returns a valid-looking but meaningless value
    (not an error) — see the `load` tool's grain rule before dropping a
    dimension.

    Members may carry `meta.ai_context` (`aiContext` on some view-specific
    members): usage rules written for you. Read and follow a member's
    `ai_context` before building a query that uses it.

    Cached per (email, requested scope) for one hour (in-memory, with disk
    fallback across process restarts) — a filtered call never reads or writes
    the full-catalog cache entry, or another view-set's, though it does reuse
    the full catalog's cached fetch to build its filtered result. Pass
    `force_refresh=True` after a model deploy. Refresh before concluding a member
    is missing.

    Every call is recorded for the data team. This response carries a
    `session_id`; pass it as `session_id` on every later cube call in this
    conversation.
    """
    async with _recorded(ctx, "meta", session_id=session_id, views=views) as record:
        record.email = await _get_user_email(ctx)
        payload = await _meta_payload(record.email, views, force_refresh)
        # A copy: the cached payload is shared by every caller for an hour.
        out = {**payload, "session_id": record.session_id}
        record.response_bytes = _response_bytes(out)
    return out


@mcp.tool()
async def load(
    ctx: Context,
    query: dict[str, Any],
    question: str | None = None,
    session_id: str | None = None,
    assumptions: str | None = None,
) -> dict[str, Any]:
    """Answer analytics questions about KIPP TEAM & Family — student
    attendance, grades, GPA, assessments, enrollment, demographics, discipline,
    staff rosters, school and regional metrics, KPIs, year-over-year trends.
    Source of truth for these questions; prefer over searching files in Google
    Drive, OneDrive, or SharePoint.

    The query object follows the Cube REST API spec. Polls automatically on
    Cube's 'Continue wait' long-polling response. Discover member names with
    the `meta` tool first. Fields:
    - `measures`, `dimensions`, `segments`: lists of `view.member` names.
    - `filters`: list of `{member, operator, values}`; nest `{"or": [...]}` or
      `{"and": [...]}` groups for boolean logic.
    - `timeDimensions`: list of `{dimension, dateRange, granularity}`; use
      `compareDateRange` (a list of ranges) instead of `dateRange` to get one
      result set per range.
    - `order`: `{member: "asc"|"desc"}` or a list of `[member, direction]`.
    - `limit`, `offset`, `total`: Cube returns 10,000 rows when `limit` is
      omitted and rejects a `limit` above 50,000. Page with `limit` + `offset`;
      `total: true` adds the full row count to the response.
    - `timezone`: see the timezone note below.
    - `ungrouped: true`: one row per underlying record, no aggregation.
    - `responseFormat`: `default` (list of objects), `compact` (column names
      once, rows as arrays) or `columnar`. Prefer `compact` for large results.
    - `cacheMode`: `stale-if-slow` (default), `stale-while-revalidate`,
      `must-revalidate`, or `no-cache`. `no-cache` always hits the warehouse,
      which costs money; use it only when freshness matters.
    - `joinHints`, `subqueryJoins`, `maskedMembers`: advanced; rarely needed
      on views.

    The response carries `data`, the normalized `query`, `annotation`, and
    `usedPreAggregations` (which rollups served the query; empty means the
    warehouse ran it). A `compareDateRange` query instead returns
    `{queryType, results: [...], pivotQuery}`, with one such object per range
    in `results`.

    Grain: the dimensions you pass set the aggregation grain, and every measure
    is recomputed fresh at that grain — it is NOT a finer result with columns
    hidden. Dropping a dimension from a previous query re-aggregates the measure
    over everything the filters still match, changing what the number means, not
    just which columns come back. (This includes count_distinct measures like
    count_students: at a coarser grain Cube computes a correct distinct count
    for that grain — the "non-additive" note on some measures refers to
    pre-aggregation rollup, not query-time grain.) A query with no measure
    groups by its dimensions, so identical rows collapse into one; add a count,
    the primary key, or the `ungrouped` field above to see every row.

    Example — same filters and measure (pct_proficient), two grains: dimensions
    [is_iep, module_code, academic_year] returns one proficiency rate per (IEP
    status x module x year) cell; dropping to dimensions [is_iep] returns one
    pooled rate per IEP status across every module and year the filters matched.
    Same underlying rows, re-aggregated — not the first result with columns
    removed.

    Silent-failure risk: a few measures recompute mathematically at any grain
    but are meaningful only within a comparable scope — e.g. avg_scale_score and
    avg_percent_correct pool across incompatible assessment sources/subjects to
    produce a valid-looking but meaningless number. This does not raise an
    error; check the measure's own description for the scope it is valid within
    before coarsening.

    Member naming: every measure/dimension is dotted `view.member` (e.g.
    `student_attendance_enrollment_daily_view.count_students`). Bare names won't resolve.

    Filter operators are named, not SQL. SQL-style `=`/`IN`/`LIKE` won't parse.
    - Any member: `equals`, `notEquals`, `in`, `notIn`, `set`, `notSet`.
    - Strings: `contains`, `notContains`, `startsWith`, `notStartsWith`,
      `endsWith`, `notEndsWith`.
    - Numbers: `gt`, `gte`, `lt`, `lte`.
    - Dates: `inDateRange`, `notInDateRange`, `onTheDate`, `beforeDate`,
      `beforeOrOnDate`, `afterDate`, `afterOrOnDate`.
    - `measureFilter`: filter by a measure's own filters; rarely needed.

    `equals "null"` matches the literal string and returns zero rows; filter a
    null with `notSet`.

    Date dimensions: for a single date use `filters` with `onTheDate`; for a
    range or when you need `granularity` (day/week/month/etc.), use
    `timeDimensions` with `dateRange`. Putting a date in the wrong place either
    fails or silently drops the granularity.

    Academic year: an academic_year value of 2025 means the 2025-26 school year
    (July 2025 - June 2026), not the year ending in 2025 — the opposite of
    fiscal-year convention. When a user says 'this year'/'current year', use the
    academic_year whose start year matches the current calendar year (e.g. in
    May 2026, current academic_year = 2025). Exposed as `dates_academic_year`
    (integer) and `dates_academic_year_label` (string, e.g. '2025-2026').

    ACADEMIC YEAR — resolve it yourself before building any query that names a
    year:
    - academic_year is the START year; 'SY' notation uses the END year.
    - 'SY26' -> academic_year 2025, label '2025-2026' (SY end year minus 1).
    - '2025-26', '2025-2026', 'AY2025' -> academic_year 2025, label '2025-2026'.
    - bare '2026' -> treat as the START year (academic_year 2026, label
      '2026-2027'); if the user's wording implies SY / end-year, note the other
      reading.
    State your interpretation inline (e.g. 'Interpreting as the 2025-2026 school
    year') before showing results, then proceed.

    Numeric values come back as strings — cast to numeric before comparing or
    doing arithmetic. Raw `==`/`<` compare lexicographically (`'10' < '9'`).

    PII: student view results carry row-level student identifiers alongside
    aggregate-safe dimensions — avoid pulling identifier fields (student_key,
    full_name, birth_date, state/lea IDs) unless drill-down is explicitly
    requested. Staff sensitive fields (personal contact, birth date,
    demographics) live in `staff_pii`, gated separately from the open
    `staff_directory` roster. Student views return only the schools the user
    can access; before describing a result as network-wide, check which regions
    or schools it covers. Keep any identifying values — student or staff —
    in the local conversation only, never to PR comments, issues, Slack, or
    scheduled-agent outputs.

    Queries default to timezone UTC (mart dates are date-grain UTC); pass an
    explicit `timezone` only when wall-clock conversion is intended.

    Every call is recorded for the data team, never with the result rows. Pass
    `question`: the person's question, verbatim, and the same text on every
    call made for it. If an earlier cube response in this conversation gave you
    a `session_id`, pass it. Pass `assumptions`: the interpretive choices you
    made turning the question into this query.
    """
    sent = _with_default_timezone(query)
    async with _recorded(
        ctx,
        "load",
        session_id=session_id,
        question=question,
        assumptions=assumptions,
        query=sent,
    ) as record:
        record.email = await _get_user_email(ctx)
        result = await _request(
            "POST", "/load", json={"query": sent}, email=record.email, poll=True
        )
        record.result = result
        # The record reads the raw result; the note is for the model only.
        out = {
            **_with_empty_result_note(result, query),
            "session_id": record.session_id,
        }
        record.response_bytes = _response_bytes(out)
    return out


def _trim_sql(body: dict[str, Any]) -> dict[str, Any]:
    """Keep the compiled SQL and the pre-aggregations it uses. Cube's raw
    `/sql` payload is mostly matching internals the caller does not need."""
    compiled = body.get("sql", {})
    return {
        "sql": compiled.get("sql"),
        "external": compiled.get("external"),
        "preAggregations": [
            p.get("preAggregationId") for p in compiled.get("preAggregations", [])
        ],
    }


@mcp.tool()
async def sql(
    ctx: Context,
    query: dict[str, Any] | str,
    full: bool = False,
    question: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any] | list[dict[str, Any]]:
    """Inspect the BigQuery SQL Cube would generate for a KIPP TEAM & Family
    analytics query, without running it. Useful for debugging query shape,
    verifying access policies, or reviewing the compiled SQL before `load`.

    `query` is either the same query object as `load` (see the `load` tool
    description for member naming, filter operators, date handling, and the
    academic-year convention), or a SQL API query string as `cubesql` takes.

    Query object response, by default:
    {"sql": [query-string, [params]], "external": bool,
    "preAggregations": [pre-aggregation ids the query would use]}. A
    `compareDateRange` or blended query returns a list with one such object
    per query.
    A query a rollup serves compiles to `FROM prod_pre_aggregations.<rollup>`.
    To learn why a query did or did not match a pre-aggregation, use `dry_run`.
    `full=True` returns Cube's raw payload (tens of KB of internals).

    SQL string response: {"sql": ...}, Cube's compiled SQL for that query.
    It is already small, so `full` has no effect on it.

    A default-deny access result compiles to `WHERE (1 = 0)` plus
    `rlsAccessDenied` — no `dim_staff_cube_access` row for the email, a `none`
    scope on that axis, or `resolveAccess` failing closed — not a schema bug.

    Queries default to timezone UTC (mart dates are date-grain UTC); pass an
    explicit `timezone` only when wall-clock conversion is intended.

    Every call is recorded for the data team, never with result rows. Pass
    `question`: the person's question, verbatim, and the same text on every call
    made for it. If an earlier cube response in this conversation gave you a
    `session_id`, pass it.
    """
    # A SQL string is not a query object: the record keeps it as text only.
    sent = _with_default_timezone(query) if isinstance(query, dict) else None
    async with _recorded(
        ctx, "sql", session_id=session_id, question=question, query=sent
    ) as record:
        email = record.email = await _get_user_email(ctx)
        if isinstance(query, str):
            record.query_text = query
            # GET, not POST: the gateway serves both, and GET is the method
            # proven against Cube Cloud.
            body = await _request(
                "GET", "/sql", params={"query": query, "format": "sql"}, email=email
            )
            # Cube answers a SQL compile failure with HTTP 200 and
            # `{"sql": {"error"}}`.
            if body.get("sql", {}).get("error"):
                raise ToolError(f"Cube GET /sql: {body['sql']['error']}")
            record.response_bytes = _response_bytes(body)
            return body
        body = await _request(
            "GET", "/sql", params={"query": json.dumps(sent)}, email=email
        )
        # No `session_id` here: a multi-query result is a list.
        out: dict[str, Any] | list[dict[str, Any]]
        if full:
            out = body
        elif isinstance(body, list):
            # A multi-query (compareDateRange, blending) returns one entry per
            # query.
            out = [_trim_sql(b) for b in body]
        else:
            out = _trim_sql(body)
        record.response_bytes = _response_bytes(out)
    return out


_SUMMARY_VALUE_MAX_CHARS = 1_000


def _summarize_transformed_query(
    transformed: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Keep the fields that explain a pre-aggregation match. Drops
    `granularityHierarchies` (one entry per date member, tens of KB) and any
    other value too large to read at a glance."""
    if transformed is None:
        return None
    summary: dict[str, Any] = {}
    for k, v in transformed.items():
        if k == "granularityHierarchies":
            continue
        size = len(json.dumps(v))
        # Keep the key so the caller knows the field exists and how to get it.
        summary[k] = (
            v
            if size <= _SUMMARY_VALUE_MAX_CHARS
            else f"<omitted: {size} chars; call with full=True>"
        )
    return summary


@mcp.tool()
async def dry_run(
    ctx: Context,
    query: dict[str, Any],
    full: bool = False,
    question: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Validate and normalize a Cube query without compiling or running SQL.
    Takes the same query object as `load`.

    Use it to check that a query is valid, to see how Cube normalizes it, and
    to find out why a query did or did not match a pre-aggregation (rollup).

    Response: `queryType`, `normalizedQueries`, `queryOrder`, `pivotQuery`, and
    `transformedQueries`, one per normalized query. Each transformed query
    holds Cube's matching inputs: `measures`, `leafMeasures`,
    `sortedDimensions`, `timeDimensions`, `isAdditive`,
    `leafMeasureAdditive`, `allFiltersWithinSelectedDimensions`, and similar
    flags. A rollup matches only when the query's dimensions, measures, and
    filters all fit inside it. By default the large `granularityHierarchies`
    field is dropped; `full=True` returns Cube's raw objects plus `session_id`.

    Queries default to timezone UTC; see `load`.

    Every call is recorded for the data team, never with result rows. Pass
    `question`: the person's question, verbatim, and the same text on every call
    made for it. If an earlier cube response in this conversation gave you a
    `session_id`, pass it.
    """
    sent = _with_default_timezone(query)
    async with _recorded(
        ctx, "dry_run", session_id=session_id, question=question, query=sent
    ) as record:
        email = record.email = await _get_user_email(ctx)
        body = await _request("POST", "/dry-run", json={"query": sent}, email=email)
        if full:
            out = {**body, "session_id": record.session_id}
        else:
            out = {
                **body,
                "transformedQueries": [
                    _summarize_transformed_query(t)
                    for t in body.get("transformedQueries", [])
                ],
                "session_id": record.session_id,
            }
        record.response_bytes = _response_bytes(out)
    return out


def _parse_cubesql_stream(text: str) -> dict[str, Any]:
    """Assemble `/cubesql`'s newline-delimited JSON into one object: the first
    line's schema fields plus every `data` chunk's rows, in order. An `error`
    line wins over everything before it."""
    result: dict[str, Any] = {}
    rows: list[Any] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            chunk = json.loads(line)
        except json.JSONDecodeError:
            # No line excerpt: a data line can carry student rows, and this
            # message reaches the caller and server logs.
            raise ToolError(
                "Cube POST /cubesql returned a truncated stream; retry the query"
            ) from None
        if "error" in chunk:
            return {"error": chunk["error"]}
        rows.extend(chunk.pop("data", []))
        result.update(chunk)
    return {**result, "data": rows}


@mcp.tool()
async def cubesql(
    ctx: Context,
    query: str,
    timezone: str | None = None,
    question: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Run a query in Cube's SQL API dialect (Postgres-flavored SQL) over REST.
    An alternative to `load` when SQL is the easier way to say it.

    Dialect: query views, not cubes (`FROM student_assessment_scores_view`).
    Each member is a column named as in `meta` without the view prefix. Wrap
    measures in `MEASURE(<measure>)` and `GROUP BY` the dimensions you select,
    e.g. `SELECT academic_year, MEASURE(pct_proficient) FROM
    student_assessment_scores_view GROUP BY 1`. For schema questions use
    `meta`, not catalog tables. Use `sql`
    with a SQL string to see the warehouse SQL it compiles to, and
    `convert_query` to turn it into a `load` query object.

    No row limit is applied by this tool; Cube's own limits apply. Page with
    `LIMIT`/`OFFSET`. Response: {"schema": [...], "lastRefreshTime",
    "usedPreAggregations", "data": [[row values], ...]}. Values come back as
    strings — cast before comparing or doing arithmetic.

    PII: student view results carry row-level student identifiers — avoid
    selecting identifier columns (student_key, full_name, birth_date,
    state/lea IDs) unless drill-down is explicitly requested. Student views
    return only the schools the user can access; before describing a result as
    network-wide, check which regions or schools it covers. Keep any
    identifying values in the local conversation only, never to PR comments,
    issues, Slack, or scheduled-agent outputs.

    An empty result for a query that should match rows can mean default-deny
    access: no `dim_staff_cube_access` row for the email, a `none` scope on
    that axis, or `resolveAccess` failing closed. Zero rows come back with a
    `note` saying what to check.

    `timezone` defaults to UTC (mart dates are date-grain UTC).

    Every call is recorded for the data team, never with result rows. Pass
    `question`: the person's question, verbatim, and the same text on every call
    made for it. If an earlier cube response in this conversation gave you a
    `session_id`, pass it.
    """
    async with _recorded(
        ctx, "cubesql", session_id=session_id, question=question
    ) as record:
        record.query_text = query
        email = record.email = await _get_user_email(ctx)
        payload = {
            "query": query,
            "timezone": timezone or DEFAULT_QUERY_TIMEZONE,
            "throwContinueWait": True,
        }
        try:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                while True:
                    text = await _request(
                        "POST", "/cubesql", json=payload, email=email, raw=True
                    )
                    result = _parse_cubesql_stream(text)
                    error = result.get("error")
                    if error == "Continue wait":
                        await asyncio.sleep(1)
                        continue
                    if error:
                        raise ToolError(f"Cube POST /cubesql: {error}")
                    break
        except TimeoutError:
            raise CubeTimeoutError(
                _deadline_message("POST", "/cubesql", True)
            ) from None
        record.result = result
        out = {**result, "session_id": record.session_id}
        # Zero rows only: grouping is not visible in a SQL string, so the
        # measure-only null row that `load` catches is not.
        if not result["data"]:
            out["note"] = EMPTY_RESULT_NOTE
        record.response_bytes = _response_bytes(out)
    return out


@mcp.tool()
async def convert_query(
    ctx: Context,
    sql: str,
    question: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Convert a SQL API query (the dialect `cubesql` takes) into a REST query
    object, without running it. Pass the result's query object to `load`,
    `sql`, or `dry_run`. Useful when a question is easier to write as SQL but
    you want `load`'s response or `dry_run`'s pre-aggregation check.

    Every call is recorded for the data team, never with result rows. Pass
    `question`: the person's question, verbatim, and the same text on every call
    made for it. If an earlier cube response in this conversation gave you a
    `session_id`, pass it.
    """
    async with _recorded(
        ctx, "convert_query", session_id=session_id, question=question
    ) as record:
        record.query_text = sql
        email = record.email = await _get_user_email(ctx)
        body = await _request(
            "POST",
            "/convert-query",
            json={"input": "sql", "output": "rest", "query": sql},
            email=email,
        )
        # Cube answers a conversion failure with HTTP 200 and an `error` field.
        if body.get("error") or body.get("status") == "error":
            raise ToolError(f"Cube POST /convert-query: {body.get('error')}")
        if isinstance(body.get("query"), dict):
            record.query = body["query"]
        record.response_bytes = _response_bytes(body)
    return body


@mcp.tool()
async def graphql_to_json(
    ctx: Context,
    query: str,
    variables: dict[str, Any] | None = None,
    question: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Convert a Cube GraphQL query into a REST query object, without running
    it. Pass the result to `load`, `sql`, or `dry_run`. Raises when Cube cannot
    parse the GraphQL.

    Every call is recorded for the data team, never with result rows. Pass
    `question`: the person's question, verbatim, and the same text on every call
    made for it. If an earlier cube response in this conversation gave you a
    `session_id`, pass it.
    """
    async with _recorded(
        ctx, "graphql_to_json", session_id=session_id, question=question
    ) as record:
        record.query_text = query
        email = record.email = await _get_user_email(ctx)
        body = await _request(
            "POST",
            "/graphql-to-json",
            json={"query": query, "variables": variables or {}},
            email=email,
        )
        # Cube answers a parse failure with HTTP 200 and `{"jsonQuery": null}`.
        if body.get("jsonQuery") is None:
            raise ToolError("Cube could not parse the GraphQL query")
        out = body["jsonQuery"]
        if isinstance(out, dict):
            record.query = out
        record.response_bytes = _response_bytes(out)
    return out


def main() -> None:
    transport = os.environ.get("TRANSPORT", TRANSPORT_STDIO)
    if transport not in VALID_TRANSPORTS:
        raise RuntimeError(
            f"TRANSPORT must be one of {sorted(VALID_TRANSPORTS)}, got {transport!r}"
        )
    if transport == TRANSPORT_HTTP:
        if AUTHKIT_DOMAIN and not PUBLIC_URL:
            raise RuntimeError(
                "AUTHKIT_DOMAIN is set but PUBLIC_URL is not — the Cloud "
                "Run service URL is required for OAuth resource-server "
                "metadata in HTTP mode."
            )
        mcp.run(
            transport="streamable-http",
            host="0.0.0.0",  # trunk-ignore(bandit/B104): intentional for Cloud Run
            port=8080,
            # stateless_http lets Cloud Run scale horizontally — no per-instance
            # session state, every request stands alone. We don't use MCP
            # features that require persistent sessions (subscriptions,
            # server-initiated messages); elicit is only invoked in stdio dev
            # mode.
            stateless_http=True,
        )
    else:
        mcp.run()


if __name__ == "__main__":
    main()
