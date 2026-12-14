from __future__ import annotations

import asyncio
import importlib.util
import json
import re
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[2] / "src" / "cube" / "mcp" / "server.py"

sys.path.insert(0, str(SCRIPT_PATH.parent / "eval"))

# trunk-ignore(pyright/reportMissingImports): eval modules load from src/cube/mcp/eval via sys.path
import arms  # noqa: E402


def _load_server(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Load src/cube/mcp/server.py under sys.modules['cube_mcp_server'].

    The script reads CUBE_REST_URL and CUBE_API_SECRET at import time, so we
    set placeholders before exec_module. Always evicts any cached module first
    so monkeypatched env vars are re-read.
    """
    sys.modules.pop("cube_mcp_server", None)
    monkeypatch.setenv("CUBE_REST_URL", "https://example.invalid/cubejs-api/v1")
    monkeypatch.setenv("CUBE_API_SECRET", "test-secret-not-used")
    spec = importlib.util.spec_from_file_location("cube_mcp_server", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["cube_mcp_server"] = module
    spec.loader.exec_module(module)
    return module


def test_module_loads(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _load_server(monkeypatch)
    assert hasattr(server, "mcp"), "FastMCP instance not found"
    assert hasattr(server, "load"), "load tool not found"
    assert hasattr(server, "meta"), "meta tool not found"
    assert hasattr(server, "sql"), "sql tool not found"
    tools = {t.name for t in server.mcp._tool_manager.list_tools()}
    assert tools == {
        "meta",
        "load",
        "sql",
        "dry_run",
        "cubesql",
        "convert_query",
        "graphql_to_json",
    }


def test_run_dispatches_to_stdio_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    monkeypatch.delenv("TRANSPORT", raising=False)
    called_with: dict[str, Any] = {}

    def fake_run(*args: object, **kwargs: object) -> None:
        called_with["args"] = args
        called_with["kwargs"] = kwargs

    monkeypatch.setattr(server.mcp, "run", fake_run)
    server.main()
    assert called_with == {"args": (), "kwargs": {}}


def test_run_dispatches_to_streamable_http_when_TRANSPORT_http(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    server = _load_server(monkeypatch)
    monkeypatch.setenv("TRANSPORT", "http")
    called_with: dict[str, Any] = {}

    def fake_run(*args: object, **kwargs: object) -> None:
        called_with["args"] = args
        called_with["kwargs"] = kwargs

    monkeypatch.setattr(server.mcp, "run", fake_run)
    server.main()
    assert called_with["kwargs"] == {
        "transport": "streamable-http",
        "host": "0.0.0.0",
        "port": 8080,
        "stateless_http": True,
    }


def test_oauth_disabled_when_AUTHKIT_DOMAIN_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    server = _load_server(monkeypatch)
    assert server.AUTHKIT_DOMAIN is None
    assert server.mcp.settings.auth is None


def test_oauth_configured_when_AUTHKIT_DOMAIN_and_PUBLIC_URL_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUTHKIT_DOMAIN", "kipp.authkit.app")
    monkeypatch.setenv("PUBLIC_URL", "https://cube-mcp.example.run.app")
    server = _load_server(monkeypatch)
    assert server.AUTHKIT_DOMAIN == "kipp.authkit.app"
    settings = server.mcp.settings.auth
    assert settings is not None
    assert str(settings.issuer_url).rstrip("/") == "https://kipp.authkit.app"
    assert (
        str(settings.resource_server_url).rstrip("/")
        == "https://cube-mcp.example.run.app"
    )


def test_main_raises_in_http_mode_when_AUTHKIT_DOMAIN_set_but_PUBLIC_URL_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUTHKIT_DOMAIN", "kipp.authkit.app")
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    monkeypatch.setenv("TRANSPORT", "http")
    server = _load_server(monkeypatch)
    with pytest.raises(RuntimeError, match="PUBLIC_URL"):
        server.main()


def test_main_raises_on_unknown_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    server = _load_server(monkeypatch)
    monkeypatch.setenv("TRANSPORT", "htp")
    with pytest.raises(RuntimeError, match="TRANSPORT must be one of"):
        server.main()


def test_jwks_verifier_rejects_invalid_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUTHKIT_DOMAIN", "kipp.authkit.app")
    monkeypatch.setenv("PUBLIC_URL", "https://cube-mcp.example.run.app")
    server = _load_server(monkeypatch)
    verifier = server.JWKSTokenVerifier(
        "kipp.authkit.app", "https://cube-mcp.example.run.app"
    )
    result = asyncio.run(verifier.verify_token("not-a-jwt"))
    assert result is None


def _auth_status(monkeypatch: pytest.MonkeyPatch, aud: str | list[str] | None) -> int:
    """POST a token signed by a test key to the HTTP app the SDK builds for
    this server, and return the status code. Only the JWKS fetch is faked, so
    the SDK's own auth wiring decides whether the token is accepted."""
    import time

    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa
    from starlette.testclient import TestClient

    monkeypatch.setenv("AUTHKIT_DOMAIN", "kipp.authkit.app")
    monkeypatch.setenv("PUBLIC_URL", "https://cube-mcp.example.run.app")
    server = _load_server(monkeypatch)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    claims: dict[str, Any] = {
        "iss": "https://kipp.authkit.app",
        "sub": "user_01",
        "email": "director@apps.teamschools.org",
        "exp": int(time.time()) + 300,
    }
    if aud is not None:
        claims["aud"] = aud
    token = jwt.encode(claims, key, algorithm="RS256")
    verifier = server._mcpserver_kwargs["token_verifier"]
    monkeypatch.setattr(
        verifier._jwks_client,
        "get_signing_key_from_jwt",
        lambda _t: MagicMock(key=key.public_key()),
    )
    app = server.mcp.streamable_http_app(stateless_http=True)
    response = TestClient(app, raise_server_exceptions=False).post(
        "/mcp", headers={"Authorization": f"Bearer {token}"}, json={}
    )
    return response.status_code


AUD_MISMATCH = "is not PUBLIC_URL"


@pytest.mark.parametrize(
    "aud",
    [
        "https://cube-mcp.example.run.app/",
        ["https://other-app.example.com", "https://cube-mcp.example.run.app"],
    ],
)
def test_token_issued_for_this_server_is_accepted_quietly(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, aud: Any
) -> None:
    assert _auth_status(monkeypatch, aud) != 401
    assert AUD_MISMATCH not in caplog.text


# Log-only until enforcement is turned on: a token for another app is still
# accepted, and the warning is the evidence that enforcing is safe.
@pytest.mark.parametrize("aud", ["https://other-app.example.com", None])
def test_token_issued_for_another_app_is_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, aud: str | None
) -> None:
    assert _auth_status(monkeypatch, aud) != 401
    assert AUD_MISMATCH in caplog.text
    assert repr(aud) in caplog.text


def test_get_user_email_reads_oauth_token_in_http_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUTHKIT_DOMAIN", "kipp.authkit.app")
    monkeypatch.setenv("PUBLIC_URL", "https://cube-mcp.example.run.app")
    server = _load_server(monkeypatch)

    access_token = server.CubeAccessToken(
        token="x",
        client_id="director@apps.teamschools.org",
        scopes=[],
        email="director@apps.teamschools.org",
    )
    monkeypatch.setattr(server, "get_access_token", lambda: access_token)

    email = server._get_user_email()
    assert email == "director@apps.teamschools.org"


def test_get_user_email_raises_in_http_mode_when_oauth_user_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUTHKIT_DOMAIN", "kipp.authkit.app")
    monkeypatch.setenv("PUBLIC_URL", "https://cube-mcp.example.run.app")
    server = _load_server(monkeypatch)

    monkeypatch.setattr(server, "get_access_token", lambda: None)

    with pytest.raises(server.MissingUserEmailError):
        server._get_user_email()


def test_get_user_email_raises_in_stdio_mode_without_email(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    monkeypatch.delenv("CUBE_USER_EMAIL", raising=False)
    server = _load_server(monkeypatch)
    monkeypatch.setattr(server, "USER_EMAIL_CACHE", tmp_path / "missing")

    with pytest.raises(server.MissingUserEmailError, match="CUBE_USER_EMAIL"):
        server._get_user_email()


def test_every_tool_is_marked_read_only(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _load_server(monkeypatch)
    for tool in asyncio.run(server.mcp.list_tools()):
        assert tool.annotations is not None, tool.name
        assert tool.annotations.read_only_hint is True, tool.name


def test_get_user_email_falls_through_to_env_var_in_stdio_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    monkeypatch.setenv("CUBE_USER_EMAIL", "engineer@apps.teamschools.org")
    server = _load_server(monkeypatch)

    email = server._get_user_email()
    assert email == "engineer@apps.teamschools.org"


def test_mint_token_puts_email_at_top_level_of_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import jwt

    server = _load_server(monkeypatch)
    # CUBE_API_SECRET is bound at module import time; patch the module attribute
    # directly so _mint_token and jwt.decode use the same key.
    secret = server.CUBE_API_SECRET
    token = server._mint_token("director@apps.teamschools.org")
    decoded = jwt.decode(token, secret, algorithms=["HS256"])
    # Cube's contextToGroups reads the top-level `email` claim per
    # src/cube/cube.js — do not nest under `securityContext` / `u` / etc.
    assert decoded["email"] == "director@apps.teamschools.org"


def test_mint_token_reuses_cached_token_within_ttl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    server._token_cache.clear()
    first = server._mint_token("director@apps.teamschools.org")
    second = server._mint_token("director@apps.teamschools.org")
    assert first == second
    # Different email → different token, cache keyed by email.
    other = server._mint_token("teacher@apps.teamschools.org")
    assert other != first


def test_meta_cache_corruption_deletes_cache_file_and_refetches(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CUBE_USER_EMAIL", "engineer@apps.teamschools.org")
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    server = _load_server(monkeypatch)

    # Point the meta cache at an isolated tmp dir.
    monkeypatch.setattr(server, "META_CACHE_DIR", tmp_path)
    cache_path = server._meta_cache_path("engineer@apps.teamschools.org", "all")
    cache_path.write_text("not-json-at-all", encoding="utf-8")
    assert cache_path.exists()

    # Stub _request so we don't actually hit Cube.
    async def fake_request(*args: object, **kwargs: object) -> dict[str, Any]:
        del args, kwargs  # signature matches _request; values unused
        return {"cubes": []}

    monkeypatch.setattr(server, "_request", fake_request)

    result = asyncio.run(server.meta(MagicMock()))

    assert result["cubes"] == []
    # Fresh cache was written (replacing the corrupt one).
    assert cache_path.exists()
    cached = json.loads(cache_path.read_text(encoding="utf-8"))
    assert cached["payload"] == {"cubes": []}


def test_meta_in_memory_cache_skips_disk_read_on_repeat_calls(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CUBE_USER_EMAIL", "engineer@apps.teamschools.org")
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    server = _load_server(monkeypatch)
    server._meta_memory_cache.clear()
    monkeypatch.setattr(server, "META_CACHE_DIR", tmp_path)

    call_count = 0

    async def fake_request(*args: object, **kwargs: object) -> dict[str, Any]:
        del args, kwargs
        nonlocal call_count
        call_count += 1
        return {"cubes": [{"name": "x"}]}

    monkeypatch.setattr(server, "_request", fake_request)

    ctx = MagicMock()
    first = asyncio.run(server.meta(ctx))
    second = asyncio.run(server.meta(ctx))
    assert first["cubes"] == second["cubes"] == [{"name": "x"}]
    # Cold call hit /meta once; second call served from memory.
    assert call_count == 1
    # Delete disk cache to prove the second hit didn't read from disk.
    server._meta_cache_path("engineer@apps.teamschools.org", "all").unlink()
    third = asyncio.run(server.meta(ctx))
    assert third["cubes"] == [{"name": "x"}]
    assert call_count == 1


def test_meta_scoped_call_filters_full_catalog_client_side(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CUBE_USER_EMAIL", "engineer@apps.teamschools.org")
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    server = _load_server(monkeypatch)
    server._meta_memory_cache.clear()
    monkeypatch.setattr(server, "META_CACHE_DIR", tmp_path)

    calls: list[tuple[str, str]] = []

    async def fake_request(method: str, path: str, *, email: str) -> dict[str, Any]:
        del email
        calls.append((method, path))
        return {
            "cubes": [
                {"name": "student_attendance_view", "measures": []},
                {"name": "staff_directory", "measures": []},
            ]
        }

    monkeypatch.setattr(server, "_request", fake_request)

    result = asyncio.run(server.meta(MagicMock(), views=["student_attendance_view"]))

    # Cube's /meta takes no view filter, and Cube Cloud's /entities endpoints
    # 403 "Required scope is missing" against our JWT (verified live). Filter
    # the one working /meta fetch here instead.
    assert calls == [("GET", "/meta")]
    assert result["cubes"] == [{"name": "student_attendance_view", "measures": []}]


def test_meta_scoped_and_full_catalog_calls_cache_separately(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CUBE_USER_EMAIL", "engineer@apps.teamschools.org")
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    server = _load_server(monkeypatch)
    server._meta_memory_cache.clear()
    monkeypatch.setattr(server, "META_CACHE_DIR", tmp_path)

    call_count = 0

    async def fake_request(*args: object, **kwargs: object) -> dict[str, Any]:
        del args, kwargs
        nonlocal call_count
        call_count += 1
        return {
            "cubes": [
                {"name": "student_attendance_view", "measures": []},
                {"name": "staff_directory", "measures": []},
            ]
        }

    monkeypatch.setattr(server, "_request", fake_request)

    full = asyncio.run(server.meta(MagicMock()))
    scoped = asyncio.run(server.meta(MagicMock(), views=["student_attendance_view"]))

    # Distinct cache entries — the filtered result didn't overwrite (or read
    # from) the full-catalog cache entry, or vice versa.
    assert full != scoped
    assert len(full["cubes"]) == 2
    assert len(scoped["cubes"]) == 1
    # One network call for the full catalog, reused (not refetched) to build
    # the filtered result.
    assert call_count == 1

    # Repeat calls hit cache, not the network, for each scope independently.
    asyncio.run(server.meta(MagicMock()))
    asyncio.run(server.meta(MagicMock(), views=["student_attendance_view"]))
    assert call_count == 1


def test_meta_scoped_call_with_multiple_views(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CUBE_USER_EMAIL", "engineer@apps.teamschools.org")
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    server = _load_server(monkeypatch)
    server._meta_memory_cache.clear()
    monkeypatch.setattr(server, "META_CACHE_DIR", tmp_path)

    async def fake_request(*args: object, **kwargs: object) -> dict[str, Any]:
        del args, kwargs
        return {
            "cubes": [
                {"name": "student_attendance_view"},
                {"name": "staff_directory"},
                {"name": "staff_pii"},
            ]
        }

    monkeypatch.setattr(server, "_request", fake_request)

    result = asyncio.run(
        server.meta(MagicMock(), views=["student_attendance_view", "staff_pii"])
    )
    assert {c["name"] for c in result["cubes"]} == {
        "student_attendance_view",
        "staff_pii",
    }


def test_meta_scoped_call_for_unknown_view_returns_empty_cubes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CUBE_USER_EMAIL", "engineer@apps.teamschools.org")
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    server = _load_server(monkeypatch)
    server._meta_memory_cache.clear()
    monkeypatch.setattr(server, "META_CACHE_DIR", tmp_path)

    async def fake_request(*args: object, **kwargs: object) -> dict[str, Any]:
        del args, kwargs
        return {"cubes": [{"name": "student_attendance_view"}]}

    monkeypatch.setattr(server, "_request", fake_request)

    result = asyncio.run(server.meta(MagicMock(), views=["does_not_exist"]))
    assert result["cubes"] == []


def test_meta_scoped_call_first_also_populates_full_catalog_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Reverse of test_meta_scoped_and_full_catalog_calls_cache_separately: a
    cold scoped call must populate the full-catalog cache entry too, so a
    subsequent full call is served from cache rather than refetching."""
    monkeypatch.setenv("CUBE_USER_EMAIL", "engineer@apps.teamschools.org")
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    server = _load_server(monkeypatch)
    server._meta_memory_cache.clear()
    monkeypatch.setattr(server, "META_CACHE_DIR", tmp_path)

    call_count = 0

    async def fake_request(*args: object, **kwargs: object) -> dict[str, Any]:
        del args, kwargs
        nonlocal call_count
        call_count += 1
        return {
            "cubes": [
                {"name": "student_attendance_view", "measures": []},
                {"name": "staff_directory", "measures": []},
            ]
        }

    monkeypatch.setattr(server, "_request", fake_request)

    scoped = asyncio.run(server.meta(MagicMock(), views=["student_attendance_view"]))
    full = asyncio.run(server.meta(MagicMock()))

    assert call_count == 1
    assert len(scoped["cubes"]) == 1
    assert len(full["cubes"]) == 2


def test_meta_force_refresh_on_scoped_call_refetches_full_catalog(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CUBE_USER_EMAIL", "engineer@apps.teamschools.org")
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    server = _load_server(monkeypatch)
    server._meta_memory_cache.clear()
    monkeypatch.setattr(server, "META_CACHE_DIR", tmp_path)

    call_count = 0

    async def fake_request(*args: object, **kwargs: object) -> dict[str, Any]:
        del args, kwargs
        nonlocal call_count
        call_count += 1
        return {"cubes": [{"name": "student_attendance_view"}]}

    monkeypatch.setattr(server, "_request", fake_request)

    asyncio.run(
        server.meta(MagicMock(), views=["student_attendance_view"], force_refresh=True)
    )
    asyncio.run(
        server.meta(MagicMock(), views=["student_attendance_view"], force_refresh=True)
    )
    assert call_count == 2


def test_with_default_timezone_injects_utc_when_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    query = {"measures": ["student_attendance_view.avg_daily_attendance"]}
    result = server._with_default_timezone(query)
    assert result["timezone"] == "UTC"
    # Original query object is not mutated.
    assert "timezone" not in query


def test_with_default_timezone_preserves_caller_timezone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    query = {"measures": ["x.count"], "timezone": "America/New_York"}
    assert server._with_default_timezone(query) is query


def test_load_and_sql_send_utc_timezone_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    server = _load_server(monkeypatch)
    monkeypatch.setenv("CUBE_USER_EMAIL", "engineer@apps.teamschools.org")

    sent: list[dict[str, Any]] = []

    async def fake_request(*args: object, **kwargs: object) -> dict[str, Any]:
        del args
        sent.append(dict(kwargs))
        return {"data": []}

    monkeypatch.setattr(server, "_request", fake_request)

    asyncio.run(server.load(MagicMock(), {"measures": ["x.count"]}))
    assert sent[0]["json"]["query"]["timezone"] == "UTC"

    asyncio.run(server.sql(MagicMock(), {"measures": ["x.count"]}))
    assert json.loads(sent[1]["params"]["query"])["timezone"] == "UTC"

    # Caller-provided timezone passes through untouched on both tools.
    asyncio.run(
        server.load(
            MagicMock(), {"measures": ["x.count"], "timezone": "America/New_York"}
        )
    )
    assert sent[2]["json"]["query"]["timezone"] == "America/New_York"


def _tool_descriptions(server: ModuleType) -> dict[str, str]:
    tools = asyncio.run(server.mcp.list_tools())
    return {t.name: " ".join((t.description or "").split()) for t in tools}


def test_load_and_meta_docstrings_carry_the_drained_mechanics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    desc = _tool_descriptions(server)
    for sentence in arms.NEW_LOAD_SENTENCES:
        assert sentence in desc["load"], sentence
    for sentence in arms.NEW_META_SENTENCES:
        assert sentence in desc["meta"], sentence


def test_empty_load_result_gets_a_note(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    server = _load_server(monkeypatch)
    monkeypatch.setenv("CUBE_USER_EMAIL", "engineer@apps.teamschools.org")

    async def fake_request(*args: object, **kwargs: object) -> dict[str, Any]:
        del args, kwargs
        return {"data": [], "annotation": {}}

    monkeypatch.setattr(server, "_request", fake_request)
    out = asyncio.run(server.load(MagicMock(), {"measures": ["x.count"]}))
    assert out["note"] == server.EMPTY_RESULT_NOTE
    assert out["data"] == []
    # The check it asks for must be runnable when nothing came back.
    assert "re-run without the narrowing filter" in server.EMPTY_RESULT_NOTE

    async def null_row(*args: object, **kwargs: object) -> dict[str, Any]:
        del args, kwargs
        return {"data": [{"x.count": None}]}

    # load hands the query through, so the measure-only null row is caught.
    monkeypatch.setattr(server, "_request", null_row)
    out = asyncio.run(server.load(MagicMock(), {"measures": ["x.count"]}))
    assert out["note"] == server.EMPTY_RESULT_NOTE


def test_multi_query_results_get_the_note_per_empty_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    payload = {"results": [{"data": []}, {"data": [{"x.count": "3"}]}]}
    out = server._with_empty_result_note(payload, {"measures": ["x.count"]})
    assert out["results"][0]["note"] == server.EMPTY_RESULT_NOTE
    assert "note" not in out["results"][1]
    assert "note" not in out


def test_measure_only_query_over_an_empty_slice_gets_the_note(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Cube answers a measure-only query over an empty slice with 1 row of
    # nulls (verified live), or 0 for a plain count, not with `data: []`.
    server = _load_server(monkeypatch)
    query = {"measures": ["x.count_scored", "x.pct_proficient"]}
    nulls = {"data": [{"x.count_scored": None, "x.pct_proficient": None}]}
    assert server._with_empty_result_note(nulls, query)["note"] == (
        server.EMPTY_RESULT_NOTE
    )
    for zero in ("0", 0):
        zeros = {"data": [{"x.count_scored": zero, "x.pct_proficient": None}]}
        assert "note" in server._with_empty_result_note(zeros, query)
    # The same row under a time dimension with no grain is still ungrouped.
    dated = query | {"timeDimensions": [{"dimension": "x.date", "dateRange": "today"}]}
    assert "note" in server._with_empty_result_note(nulls, dated)


def test_non_empty_and_non_result_payloads_are_untouched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    query = {"measures": ["x.count"]}
    rows = {"data": [{"x.count": "3"}]}
    assert "note" not in server._with_empty_result_note(dict(rows), query)
    error = {"error": "Continue wait"}
    assert server._with_empty_result_note(dict(error), query) == error
    assert server._with_empty_result_note({"data": None}, query) == {"data": None}


def test_a_grouped_single_row_is_not_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _load_server(monkeypatch)
    grouped = {"measures": ["x.count"], "dimensions": ["x.region"]}
    newark = {"data": [{"x.region": "Newark", "x.count": "0"}]}
    assert "note" not in server._with_empty_result_note(newark, grouped)
    # A real group whose dimension value is null: only the query tells it
    # apart from Cube's empty-slice row.
    unset = {"data": [{"x.region": None, "x.count": "0"}]}
    assert "note" not in server._with_empty_result_note(unset, grouped)
    by_month = {
        "measures": ["x.count"],
        "timeDimensions": [{"dimension": "x.date", "granularity": "month"}],
    }
    assert "note" not in server._with_empty_result_note(unset, by_month)
    # Two rows are never the empty-slice shape.
    two = {"data": [{"x.count": None}, {"x.count": None}]}
    assert "note" not in server._with_empty_result_note(two, {"measures": ["x.count"]})
    # An ungrouped query returns raw records; one record of 0 is a real row.
    raw = {"measures": ["x.count"], "ungrouped": True}
    zero = {"data": [{"x.count": "0"}]}
    assert "note" not in server._with_empty_result_note(zero, raw)


def test_compact_and_columnar_results_get_the_note(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    query = {"measures": ["x.count"], "responseFormat": "compact"}
    members = ["x.count"]
    for data in (
        {"members": members, "dataset": []},
        {"members": members, "dataset": [[None]]},
        {"members": members, "columns": [[]]},
        {"members": members, "columns": [["0"]]},
    ):
        out = server._with_empty_result_note({"data": data}, query)
        assert out["note"] == server.EMPTY_RESULT_NOTE, data
    for data in (
        {"members": members, "dataset": [["3"]]},
        {"members": members, "columns": [["3"]]},
    ):
        assert "note" not in server._with_empty_result_note({"data": data}, query)


def test_cubesql_zero_rows_get_the_note(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    server = _load_server(monkeypatch)
    monkeypatch.setenv("CUBE_USER_EMAIL", "engineer@apps.teamschools.org")
    body = {"text": '{"schema":[]}\n{"data":[]}\n'}

    async def fake_request(*args: object, **kwargs: object) -> str:
        del args, kwargs
        return body["text"]

    monkeypatch.setattr(server, "_request", fake_request)
    out = asyncio.run(server.cubesql(MagicMock(), "SELECT 1"))
    assert out["note"] == server.EMPTY_RESULT_NOTE
    body["text"] = '{"schema":[]}\n{"data":[["1"]]}\n'
    assert "note" not in asyncio.run(server.cubesql(MagicMock(), "SELECT 1"))


def test_no_docstring_names_cube_groups(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _load_server(monkeypatch)
    texts = [
        server.__doc__,
    ]
    texts += [t.description for t in server.mcp._tool_manager.list_tools()]
    for text in texts:
        assert "cube-*" not in (text or "")


def test_load_docstring_lists_every_operator_and_field(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    doc = server.load.__doc__
    for op in [
        "equals",
        "notEquals",
        "contains",
        "notContains",
        "startsWith",
        "notStartsWith",
        "endsWith",
        "notEndsWith",
        "in",
        "notIn",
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
    ]:
        assert f"`{op}`" in doc, op
    for field in [
        "ungrouped",
        "responseFormat",
        "cacheMode",
        "compareDateRange",
        "joinHints",
        "subqueryJoins",
        "usedPreAggregations",
        "lastUpdatedAt",
    ]:
        assert field in doc, field


FIXTURES = Path(__file__).parent / "fixtures"


def _sql_fixture() -> dict[str, Any]:
    return json.loads((FIXTURES / "cube_sql_response.json").read_text())


def _recording_request(
    monkeypatch: pytest.MonkeyPatch, server: ModuleType, reply: Any
) -> list[tuple[str, str, dict[str, Any]]]:
    """Replace server._request with a fake that records (method, path, kwargs)
    and returns `reply` (or `reply.pop(0)` when it is a list of replies)."""
    calls: list[tuple[str, str, dict[str, Any]]] = []

    async def fake_request(method: str, path: str, **kwargs: Any) -> Any:
        calls.append((method, path, kwargs))
        return reply.pop(0) if isinstance(reply, list) else reply

    monkeypatch.setenv("CUBE_USER_EMAIL", "engineer@apps.teamschools.org")
    monkeypatch.setattr(server, "_request", fake_request)
    return calls


def test_trim_sql_is_small_and_keeps_sql_and_preaggs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    raw = _sql_fixture()
    trimmed = server._trim_sql(raw)
    assert len(json.dumps(raw)) > 40_000
    assert len(json.dumps(trimmed)) < 5_000
    assert trimmed["sql"] == raw["sql"]["sql"]
    assert trimmed["external"] == raw["sql"]["external"]
    assert trimmed["preAggregations"] == [
        p["preAggregationId"] for p in raw["sql"]["preAggregations"]
    ]
    assert "canUseTransformedQuery" not in json.dumps(trimmed)


def test_trim_sql_without_preaggregations(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _load_server(monkeypatch)
    trimmed = server._trim_sql({"sql": {"sql": ["SELECT 1", []]}})
    assert trimmed["preAggregations"] == []


def test_sql_posts_object_query_and_trims(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    server = _load_server(monkeypatch)
    fixture = _sql_fixture()
    calls = _recording_request(monkeypatch, server, fixture)

    result = asyncio.run(server.sql(MagicMock(), {"measures": ["x.count"]}))
    method, path, kwargs = calls[0]
    # GET, the method the deployed tool has always used against Cube Cloud.
    assert (method, path) == ("GET", "/sql")
    assert json.loads(kwargs["params"]["query"]) == {
        "measures": ["x.count"],
        "timezone": "UTC",
    }
    assert result == server._trim_sql(fixture)

    assert (
        asyncio.run(server.sql(MagicMock(), {"measures": ["x.count"]}, full=True))
        == fixture
    )


def test_sql_posts_sql_string_with_format_sql(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    server = _load_server(monkeypatch)
    reply = {"sql": {"sql": "SELECT 1"}}
    calls = _recording_request(monkeypatch, server, reply)

    result = asyncio.run(server.sql(MagicMock(), "SELECT MEASURE(x.count) FROM x"))
    method, path, kwargs = calls[0]
    assert (method, path) == ("GET", "/sql")
    assert kwargs["params"] == {
        "query": "SELECT MEASURE(x.count) FROM x",
        "format": "sql",
    }
    assert result == reply


def _dry_run_body(transformed: list[Any]) -> dict[str, Any]:
    return {
        "queryType": "regularQuery",
        "normalizedQueries": [{}],
        "queryOrder": [{}],
        "pivotQuery": {},
        "transformedQueries": transformed,
    }


def test_dry_run_posts_query_and_summarizes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    server = _load_server(monkeypatch)
    real = _sql_fixture()["sql"]["canUseTransformedQuery"]
    body = _dry_run_body([real])
    calls = _recording_request(monkeypatch, server, body)

    result = asyncio.run(server.dry_run(MagicMock(), {"measures": ["x.count"]}))
    method, path, kwargs = calls[0]
    assert (method, path) == ("POST", "/dry-run")
    assert kwargs["json"] == {"query": {"measures": ["x.count"], "timezone": "UTC"}}
    summary = result["transformedQueries"][0]
    assert "granularityHierarchies" not in summary
    assert summary["leafMeasures"] == real["leafMeasures"]
    assert summary["allFiltersWithinSelectedDimensions"] is False
    assert len(json.dumps(result)) < 5_000
    assert result["queryType"] == "regularQuery"

    full = asyncio.run(
        server.dry_run(MagicMock(), {"measures": ["x.count"]}, full=True)
    )
    assert {k: v for k, v in full.items() if k != "session_id"} == body


def test_dry_run_summarizes_every_query_in_multi_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    server = _load_server(monkeypatch)
    big = {"leafMeasures": ["v.m"], "granularityHierarchies": {"x": ["y"] * 5000}}
    _recording_request(monkeypatch, server, _dry_run_body([big, big]))

    result = asyncio.run(server.dry_run(MagicMock(), {"measures": ["x.count"]}))
    assert result["transformedQueries"] == [{"leafMeasures": ["v.m"]}] * 2


def test_summarize_transformed_query_handles_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    assert server._summarize_transformed_query(None) is None


CUBESQL_STREAM = (
    '{"schema":[{"name":"c","column_type":"Int64"}],'
    '"lastRefreshTime":"t","usedPreAggregations":{}}\n'
    '{"data":[["1"],["2"]]}\n'
    '{"data":[["3"]]}\n'
)


def test_parse_cubesql_stream_assembles_chunks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    out = server._parse_cubesql_stream(CUBESQL_STREAM)
    assert out == {
        "schema": [{"name": "c", "column_type": "Int64"}],
        "lastRefreshTime": "t",
        "usedPreAggregations": {},
        "data": [["1"], ["2"], ["3"]],
    }


def test_parse_cubesql_stream_error_line(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _load_server(monkeypatch)
    out = server._parse_cubesql_stream('{"schema":[]}\n{"error":"boom"}\n')
    assert out == {"error": "boom"}


def test_parse_cubesql_stream_truncated_line(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _load_server(monkeypatch)
    with pytest.raises(server.ToolError, match="/cubesql"):
        server._parse_cubesql_stream('{"schema":[]}\n{"data":[[1')


def test_cubesql_posts_sql_with_utc_and_continue_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    server = _load_server(monkeypatch)
    calls = _recording_request(monkeypatch, server, CUBESQL_STREAM)

    result = asyncio.run(server.cubesql(MagicMock(), "SELECT 1"))
    method, path, kwargs = calls[0]
    assert (method, path) == ("POST", "/cubesql")
    assert kwargs["raw"] is True
    assert kwargs["json"] == {
        "query": "SELECT 1",
        "timezone": "UTC",
        "throwContinueWait": True,
    }
    assert result["data"] == [["1"], ["2"], ["3"]]


def test_cubesql_polls_on_continue_wait_then_returns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    server = _load_server(monkeypatch)
    calls = _recording_request(
        monkeypatch, server, ['{"error":"Continue wait"}', CUBESQL_STREAM]
    )

    async def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(server.asyncio, "sleep", no_sleep)
    result = asyncio.run(server.cubesql(MagicMock(), "SELECT 1"))
    assert len(calls) == 2
    assert len(result["data"]) == 3


def test_cubesql_raises_at_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    server = _load_server(monkeypatch)

    async def always_wait(*args: Any, **kwargs: Any) -> str:
        del args, kwargs
        return '{"error":"Continue wait"}'

    monkeypatch.setenv("CUBE_USER_EMAIL", "engineer@apps.teamschools.org")
    monkeypatch.setattr(server, "_request", always_wait)
    # A zero budget puts the first 'Continue wait' past the deadline. Patching
    # time.monotonic instead would freeze asyncio's own clock and hang.
    monkeypatch.setattr(server, "TIMEOUT_SECONDS", 0)
    with pytest.raises(server.ToolError, match="did not complete"):
        asyncio.run(server.cubesql(MagicMock(), "SELECT 1"))


def test_cubesql_raises_cube_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    server = _load_server(monkeypatch)
    _recording_request(monkeypatch, server, '{"error":"Table not found"}\n')
    with pytest.raises(server.ToolError, match="Table not found"):
        asyncio.run(server.cubesql(MagicMock(), "SELECT 1"))


def test_convert_query_posts_sql_to_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    server = _load_server(monkeypatch)
    reply = {"query": {"measures": ["v.m"]}}
    calls = _recording_request(monkeypatch, server, reply)

    result = asyncio.run(server.convert_query(MagicMock(), "SELECT 1"))
    method, path, kwargs = calls[0]
    assert (method, path) == ("POST", "/convert-query")
    assert kwargs["json"] == {"input": "sql", "output": "rest", "query": "SELECT 1"}
    assert result == reply


def test_graphql_to_json_returns_json_query(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    server = _load_server(monkeypatch)
    calls = _recording_request(
        monkeypatch, server, {"jsonQuery": {"measures": ["v.m"]}}
    )

    result = asyncio.run(server.graphql_to_json(MagicMock(), "{ cube { v { m } } }"))
    method, path, kwargs = calls[0]
    assert (method, path) == ("POST", "/graphql-to-json")
    assert kwargs["json"] == {"query": "{ cube { v { m } } }", "variables": {}}
    assert result == {"measures": ["v.m"]}


def test_graphql_to_json_raises_on_null(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    server = _load_server(monkeypatch)
    _recording_request(monkeypatch, server, {"jsonQuery": None})
    with pytest.raises(server.ToolError, match="could not parse"):
        asyncio.run(server.graphql_to_json(MagicMock(), "{ nope"))


def test_every_tool_sends_minted_token(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    monkeypatch.setenv("CUBE_USER_EMAIL", "engineer@apps.teamschools.org")
    server = _load_server(monkeypatch)
    server._token_cache.clear()
    replies: dict[str, Any] = {
        "/load": {"data": []},
        "/sql": _sql_fixture(),
        "/dry-run": _dry_run_body([]),
        "/cubesql": CUBESQL_STREAM,
        "/convert-query": {"query": {}},
        "/graphql-to-json": {"jsonQuery": {}},
    }
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/cubejs-api/v1")
        seen.append((path, request.headers["Authorization"]))
        reply = replies[path]
        if isinstance(reply, str):
            return httpx.Response(200, text=reply)
        return httpx.Response(200, json=reply)

    monkeypatch.setattr(
        server,
        "client",
        httpx.AsyncClient(
            base_url=server.CUBE_REST_URL, transport=httpx.MockTransport(handler)
        ),
    )
    query = {"measures": ["x.count"]}
    asyncio.run(server.load(MagicMock(), query))
    asyncio.run(server.sql(MagicMock(), query))
    asyncio.run(server.dry_run(MagicMock(), query))
    asyncio.run(server.cubesql(MagicMock(), "SELECT 1"))
    asyncio.run(server.convert_query(MagicMock(), "SELECT 1"))
    asyncio.run(server.graphql_to_json(MagicMock(), "{ x }"))

    token = server._mint_token("engineer@apps.teamschools.org")
    assert [p for p, _ in seen] == list(replies)
    for _, header in seen:
        assert header == token
        assert not header.startswith("Bearer ")


def test_sql_trims_each_query_of_a_multi_query(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    server = _load_server(monkeypatch)
    fixture = _sql_fixture()
    # compareDateRange/blending: Cube returns one {sql, dataSource} per query.
    body = [fixture, fixture]
    # Wrapped: a list reply is read as a queue of replies.
    _recording_request(monkeypatch, server, [body])
    result = asyncio.run(server.sql(MagicMock(), {"measures": ["x.count"]}))
    assert result == [server._trim_sql(fixture)] * 2


def test_sql_string_raises_on_cube_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    server = _load_server(monkeypatch)
    _recording_request(monkeypatch, server, {"sql": {"error": "bad sql"}})
    with pytest.raises(server.ToolError, match="bad sql"):
        asyncio.run(server.sql(MagicMock(), "SELECT nope"))


def test_convert_query_raises_on_cube_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    server = _load_server(monkeypatch)
    _recording_request(
        monkeypatch, server, {"status": "error", "query": None, "error": "bad sql"}
    )
    with pytest.raises(server.ToolError, match="bad sql"):
        asyncio.run(server.convert_query(MagicMock(), "SELECT nope"))


def test_request_enforces_total_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    monkeypatch.setenv("CUBE_USER_EMAIL", "engineer@apps.teamschools.org")
    server = _load_server(monkeypatch)

    class SlowClient:
        async def request(self, *args: Any, **kwargs: Any) -> httpx.Response:
            del args, kwargs
            await asyncio.sleep(5)
            raise AssertionError("deadline not enforced")

    monkeypatch.setattr(server, "client", SlowClient())
    monkeypatch.setattr(server, "TIMEOUT_SECONDS", 0.05)
    with pytest.raises(server.ToolError, match="did not complete"):
        asyncio.run(server.load(MagicMock(), {"measures": ["x.count"]}))

    # A tool that does not poll must not blame 'Continue wait' polling.
    with pytest.raises(server.ToolError, match="did not complete") as excinfo:
        asyncio.run(server.sql(MagicMock(), {"measures": ["x.count"]}))
    assert "Continue wait" not in str(excinfo.value)


def test_summarize_transformed_query_marks_omitted_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    wide = [f"v.dimension_{i}" for i in range(200)]
    summary = server._summarize_transformed_query(
        {"sortedDimensions": wide, "granularityHierarchies": {"x": []}}
    )
    # Too large to inline, but the key stays so the caller knows to ask for it.
    assert "full=True" in summary["sortedDimensions"]
    assert "granularityHierarchies" not in summary


def test_load_docstring_describes_multi_query_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    assert "`results`" in server.load.__doc__


def test_cube_error_reaches_the_caller(monkeypatch: pytest.MonkeyPatch) -> None:
    # The SDK replaces any non-ToolError exception text with a generic message.
    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    server = _load_server(monkeypatch)
    _recording_request(monkeypatch, server, {"jsonQuery": None})
    with pytest.raises(server.ToolError, match="could not parse"):
        asyncio.run(
            server.mcp.call_tool("graphql_to_json", {"query": "{ nope"}, MagicMock())
        )


def test_request_raises_tool_error_on_http_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    monkeypatch.delenv("AUTHKIT_DOMAIN", raising=False)
    monkeypatch.setenv("CUBE_USER_EMAIL", "engineer@apps.teamschools.org")
    server = _load_server(monkeypatch)

    class RejectingClient:
        async def request(self, *args: Any, **kwargs: Any) -> httpx.Response:
            del args, kwargs
            return httpx.Response(400, text='{"error": "Cube member not found"}')

    monkeypatch.setattr(server, "client", RejectingClient())
    with pytest.raises(server.ToolError, match="400.*member not found"):
        asyncio.run(server.load(MagicMock(), {"measures": ["x.count"]}))


def test_clip_cuts_long_text_and_passes_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    assert server._clip(None) is None
    assert server._clip("short") == "short"
    assert len(server._clip("x" * 20_000)) == server.CALL_RECORD_TEXT_LIMIT


def test_resolve_session_id_mints_when_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import uuid

    server = _load_server(monkeypatch)
    for raw in (None, "", "   "):
        session_id, minted = server._resolve_session_id(raw)
        assert minted is True
        assert str(uuid.UUID(session_id)) == session_id


def test_resolve_session_id_reuses_and_normalizes_a_valid_uuid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    canonical = "1b4e28ba-2fa1-11d2-883f-0016d3cca427"
    for raw in (canonical, canonical.upper(), "{" + canonical + "}", f" {canonical} "):
        assert server._resolve_session_id(raw) == (canonical, False)


def test_resolve_session_id_replaces_a_non_uuid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    session_id, minted = server._resolve_session_id("Student A's session")
    assert minted is True
    assert "Student" not in session_id


def test_members_referenced_walks_every_query_part(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    query = {
        "measures": ["v.count_students"],
        "dimensions": ["v.school_name"],
        "segments": ["v.active"],
        "timeDimensions": [{"dimension": "v.dates_date_day", "granularity": "month"}],
        "filters": [
            {"member": "v.region", "operator": "equals", "values": ["Newark"]},
            {
                "or": [
                    {"member": "v.grade", "operator": "equals", "values": ["9"]},
                    {"and": [{"dimension": "v.is_iep", "operator": "set"}]},
                ]
            },
        ],
        "order": {"v.count_students": "desc"},
    }
    assert server._members_referenced(query) == [
        "v.active",
        "v.count_students",
        "v.dates_date_day",
        "v.grade",
        "v.is_iep",
        "v.region",
        "v.school_name",
    ]
    # Filter VALUES never appear: only member names.
    assert "Newark" not in server._members_referenced(query)


def test_members_referenced_accepts_list_form_order_and_skips_junk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    query = {
        "measures": ["a.x", 7],
        "order": [["b.y", "asc"], "not-a-pair", []],
        "filters": ["not-a-dict"],
        "timeDimensions": [{"granularity": "day"}],
    }
    assert server._members_referenced(query) == ["a.x", "b.y"]
    assert server._members_referenced({}) == []


def test_views_referenced_takes_the_text_before_the_first_dot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    assert server._views_referenced(["b.y", "a.x", "a.z", "bare"]) == ["a", "b", "bare"]


def test_load_summary_reads_the_load_response_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    payload = {
        "data": [{"v.count": "1"}, {"v.count": "2"}],
        "external": True,
        "usedPreAggregations": {
            "prod_pre_aggregations.v_rollup_abc123": {
                "preAggregationId": "v.rollup",
                "targetTableName": "prod_pre_aggregations.v_rollup_abc123",
            }
        },
        "lastRefreshTime": "2026-10-08T03:00:00.000Z",
    }
    assert server._load_summary(payload) == {
        "external": True,
        "used_pre_aggregations": ["v.rollup"],
        "last_refresh_time": "2026-10-08T03:00:00.000Z",
        "row_count": 2,
    }


def test_load_summary_tolerates_missing_and_odd_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    assert server._load_summary({"data": []}) == {
        "external": None,
        "used_pre_aggregations": [],
        "last_refresh_time": None,
        "row_count": 0,
    }
    # An entry without preAggregationId falls back to its key.
    odd = {"data": [], "usedPreAggregations": {"some_table": "not-a-dict"}}
    assert server._load_summary(odd)["used_pre_aggregations"] == ["some_table"]
    assert (
        server._load_summary({"usedPreAggregations": []})["used_pre_aggregations"] == []
    )


def test_load_summary_combines_a_multi_query_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    payload = {
        "results": [
            {
                "data": [{"a": 1}],
                "external": True,
                "lastRefreshTime": "2026-10-08T03:00:00Z",
            },
            {
                "data": [{"a": 2}, {"a": 3}],
                "external": False,
                "lastRefreshTime": "2026-10-07T03:00:00Z",
            },
            "not-a-dict",
        ]
    }
    summary = server._load_summary(payload)
    assert summary["row_count"] == 3
    # Served by a pre-aggregation only if every part was.
    assert summary["external"] is False
    # The stalest refresh time: how old the oldest part of the answer is.
    assert summary["last_refresh_time"] == "2026-10-07T03:00:00Z"


CALL_RECORD_ENVELOPE = {"event", "severity"}


def _logged(
    capsys: pytest.CaptureFixture[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse the call lines and the text lines the server wrote to stderr."""
    calls: list[dict[str, Any]] = []
    texts: list[dict[str, Any]] = []
    for line in capsys.readouterr().err.splitlines():
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(parsed, dict):
            continue
        if parsed.get("event") == "cube_mcp_call":
            calls.append(parsed)
        elif parsed.get("event") == "cube_mcp_call_text":
            texts.append(parsed)
    return calls, texts


def _call_records(capsys: pytest.CaptureFixture[str]) -> list[dict[str, Any]]:
    return _logged(capsys)[0]


def _stdio_server(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, **env: str
) -> ModuleType:
    """Load the server in stdio mode with an isolated meta cache and the
    call-record settings unset unless passed in `env`."""
    monkeypatch.setenv("CUBE_USER_EMAIL", "engineer@apps.teamschools.org")
    for name in (
        "AUTHKIT_DOMAIN",
        "PUBLIC_URL",
        "SERVER_SHA",
    ):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    server = _load_server(monkeypatch)
    server._meta_memory_cache.clear()
    monkeypatch.setattr(server, "META_CACHE_DIR", tmp_path)
    return server


def _sample_record(server: ModuleType, **overrides: Any) -> Any:
    fields = {
        "tool": "load",
        "session_id": "1b4e28ba-2fa1-11d2-883f-0016d3cca427",
        "session_id_minted": False,
        "question": "How many students are enrolled?",
        "assumptions": "Current academic year",
        "query": {"measures": ["v.count_students"], "timezone": "UTC"},
        "email": "engineer@apps.teamschools.org",
        "result": {"data": [{"v.count_students": "5"}]},
    }
    fields.update(overrides)
    return server._CallRecord(**fields)


def test_row_keys_equal_the_allowlist_on_every_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    variants = [
        {},
        {"result": {"data": []}},
        {"result": None, "error": "boom"},
        {"tool": "meta", "query": None, "views": ["v"], "result": None},
        {"tool": "sql", "result": {"sql": {"sql": ["select 1", []]}}},
    ]
    for overrides in variants:
        record = _sample_record(server, **overrides)
        assert tuple(record.call_row()) == server.CALL_RECORD_FIELDS
        assert tuple(record.text_row()) == server.CALL_TEXT_FIELDS


def test_row_outcome_and_load_fields(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    ok = _sample_record(server)
    assert ok.call_row()["outcome"] == "ok"
    assert ok.call_row()["row_count"] == 1
    assert ok.call_row()["members_referenced"] == ["v.count_students"]
    assert ok.call_row()["views_referenced"] == ["v"]
    assert json.loads(ok.call_row()["query_shape"]) == ok.query
    assert json.loads(ok.text_row()["query_json"]) == {
        "measures": ["v.count_students"],
        "timezone": "UTC",
    }

    empty = _sample_record(server, result={"data": []})
    assert empty.call_row()["outcome"] == "empty"

    error = _sample_record(server, result=None, error="Cube POST /load 400: bad")
    assert error.call_row()["outcome"] == "error"
    assert error.text_row()["error_message"] == "Cube POST /load 400: bad"


def test_row_leaves_load_fields_null_on_meta_and_sql(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    meta = _sample_record(
        server, tool="meta", query=None, views=["b", "a"], result={"cubes": []}
    )
    meta_row = meta.call_row()
    assert meta_row["views_referenced"] == ["a", "b"]
    assert meta_row["members_referenced"] is None
    assert meta.text_row()["query_json"] is None
    for key in ("external", "used_pre_aggregations", "last_refresh_time", "row_count"):
        assert meta_row[key] is None
    assert _sample_record(server, tool="sql").call_row()["row_count"] is None


def test_row_never_emits_an_empty_list(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    row = _sample_record(server, tool="meta", query=None, views=None).call_row()
    assert row["views_referenced"] is None
    assert row["used_pre_aggregations"] is None
    assert not any(value == [] for value in row.values())


def test_blank_question_is_not_a_question(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    for question in (None, "", "   "):
        row = _sample_record(server, question=question).call_row()
        assert row["has_question"] is False
    assert _sample_record(server).call_row()["has_question"] is True


def test_text_line_clips_long_text(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    huge = {
        "filters": [
            {
                "member": "v.student_number",
                "operator": "equals",
                "values": ["1" * 50_000],
            }
        ]
    }
    record = _sample_record(
        server,
        query=huge,
        question="q" * 20_000,
        assumptions="a" * 50_000,
        error="e" * 50_000,
    )
    text = record.text_row()
    assert len(text["question"]) == 10_000
    for key in ("assumptions", "query_json", "error_message"):
        assert len(text[key]) == server.CALL_RECORD_TEXT_LIMIT
    assert len(json.dumps(text)) < 256_000


def test_server_sha_defaults_to_local(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    assert _sample_record(server).call_row()["server_sha"] == "local"
    server = _stdio_server(monkeypatch, tmp_path, SERVER_SHA="abc123")
    assert _sample_record(server).call_row()["server_sha"] == "abc123"


def test_emit_writes_a_call_line_then_a_text_line(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    server._emit_call_record(_sample_record(server))
    calls, texts = _logged(capsys)
    assert len(calls) == len(texts) == 1
    assert calls[0]["severity"] == texts[0]["severity"] == "INFO"
    assert set(calls[0]) - CALL_RECORD_ENVELOPE == set(server.CALL_RECORD_FIELDS)
    assert set(texts[0]) - CALL_RECORD_ENVELOPE == set(server.CALL_TEXT_FIELDS)


def test_emit_failure_does_not_break_the_call(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    record = _sample_record(server)

    def broken_row() -> dict[str, Any]:
        raise RuntimeError("serializer exploded")

    monkeypatch.setattr(record, "call_row", broken_row)
    monkeypatch.setattr(record, "text_row", broken_row)
    server._emit_call_record(record)  # must not raise


def test_recorded_marks_errors_and_reraises_the_same_exception(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    boom = ValueError("bad query")

    async def run() -> None:
        async with server._recorded(MagicMock(), "load", session_id=None, query={}):
            raise boom

    with pytest.raises(ValueError) as caught:
        asyncio.run(run())
    assert caught.value is boom
    [record], [text] = _logged(capsys)
    assert record["outcome"] == "error"
    assert record["error_type"] == "ValueError"
    assert record["response_bytes"] is None
    assert text["error_message"] == "bad query"
    assert record["session_id_minted"] is True
    assert server._current_call.get() is None


def test_recorded_reads_the_client_user_agent(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    ctx = MagicMock()
    ctx.headers = {"user-agent": "claude-ai/1.0"}

    async def run() -> None:
        async with server._recorded(ctx, "meta", session_id=None):
            pass

    asyncio.run(run())
    assert _call_records(capsys)[0]["client"] == "claude-ai/1.0"
    # A MagicMock ctx (no real headers) or stdio's None gives null, not junk.
    assert server._client_user_agent(MagicMock()) is None


class _FakeResponse:
    def __init__(self, body: dict[str, Any]) -> None:
        self.status_code = 200
        self.text = json.dumps(body)
        self._body = body

    def json(self) -> dict[str, Any]:
        return self._body


class _FakeClient:
    """Stands in for the httpx client: returns `bodies` in order and keeps the
    headers of every request."""

    def __init__(self, bodies: list[dict[str, Any]]) -> None:
        self.bodies = list(bodies)
        self.sent_headers: list[dict[str, str]] = []

    async def request(
        self, method: str, path: str, *, headers: dict[str, str], **kwargs: Any
    ) -> _FakeResponse:
        del method, path, kwargs
        self.sent_headers.append(dict(headers))
        return _FakeResponse(self.bodies.pop(0))


def test_request_sends_the_call_id_on_every_poll(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    fake = _FakeClient(
        [{"error": "Continue wait"}, {"error": "Continue wait"}, {"data": []}]
    )
    monkeypatch.setattr(server, "client", fake)

    async def no_sleep(_seconds: float) -> None:
        return None

    # Replace the server module's `asyncio` name only, never the real
    # `asyncio.sleep` the test's own event loop uses.
    monkeypatch.setattr(
        server,
        "asyncio",
        SimpleNamespace(
            sleep=no_sleep,
            timeout=asyncio.timeout,
            CancelledError=asyncio.CancelledError,
        ),
    )

    async def run() -> None:
        async with server._recorded(
            MagicMock(), "load", session_id=None, query={}
        ) as record:
            record.result = await server._request(
                "POST",
                "/load",
                email="engineer@apps.teamschools.org",
                poll=True,
                json={},
            )

    asyncio.run(run())
    [logged] = _call_records(capsys)
    ids = {h["x-request-id"] for h in fake.sent_headers}
    assert len(fake.sent_headers) == 3
    assert ids == {logged["cube_request_id"]}
    assert isinstance(logged["latency_ms"], int)


def test_request_without_a_recorded_call_sends_no_request_id(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    fake = _FakeClient([{"data": []}])
    monkeypatch.setattr(server, "client", fake)
    asyncio.run(server._request("GET", "/meta", email="engineer@apps.teamschools.org"))
    assert "x-request-id" not in fake.sent_headers[0]


def _fake_cube(
    server: ModuleType, monkeypatch: pytest.MonkeyPatch, body: dict[str, Any] | str
) -> None:
    async def fake_request(*args: object, **kwargs: object) -> dict[str, Any] | str:
        del args, kwargs
        return body

    monkeypatch.setattr(server, "_request", fake_request)


def test_each_tool_logs_two_allowlisted_lines(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(
        server, monkeypatch, {"data": [{"v.count": "1"}], "cubes": [], "sql": {}}
    )
    ctx = MagicMock()
    asyncio.run(server.meta(ctx))
    asyncio.run(server.load(ctx, {"measures": ["v.count"]}))
    asyncio.run(server.sql(ctx, {"measures": ["v.count"]}))
    calls, texts = _logged(capsys)
    assert [r["tool"] for r in calls] == ["meta", "load", "sql"]
    for call, text in zip(calls, texts, strict=True):
        assert set(call) - CALL_RECORD_ENVELOPE == set(server.CALL_RECORD_FIELDS)
        assert set(text) - CALL_RECORD_ENVELOPE == set(server.CALL_TEXT_FIELDS)
        for key in ("cube_request_id", "ts", "tool", "session_id"):
            assert call[key] == text[key]
        assert call["outcome"] == "ok"
        assert call["email"] == "engineer@apps.teamschools.org"


def test_free_text_reaches_only_the_text_line(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, {"data": []})
    asyncio.run(
        server.load(
            MagicMock(),
            {"measures": ["v.count"]},
            question="Q-MARKER-1",
            assumptions="A-MARKER-1",
        )
    )
    [call], [text] = _logged(capsys)
    assert text["question"] == "Q-MARKER-1"
    assert text["assumptions"] == "A-MARKER-1"
    assert call["has_question"] is True
    assert "MARKER" not in json.dumps(call)


def test_response_bytes_matches_the_returned_payload(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, {"data": [{"v.count": "1"}]})
    out = asyncio.run(server.load(MagicMock(), {"measures": ["v.count"]}))
    [call], _ = _logged(capsys)
    assert call["response_bytes"] == len(json.dumps(out, default=str).encode("utf-8"))


def test_text_line_failure_still_writes_call_line(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, {"data": [{"v.count": "1"}]})

    def broken_text_row(_self: object) -> dict[str, Any]:
        raise RuntimeError("text line exploded")

    monkeypatch.setattr(server._CallRecord, "text_row", broken_text_row)
    out = asyncio.run(server.load(MagicMock(), {"measures": ["v.count"]}))
    assert out["data"] == [{"v.count": "1"}]
    calls, texts = _logged(capsys)
    assert len(calls) == 1
    assert texts == []


def test_load_logs_empty_and_the_query_sent(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, {"data": []})
    asyncio.run(server.load(MagicMock(), {"measures": ["v.count"]}))
    [record], [text] = _logged(capsys)
    assert record["outcome"] == "empty"
    assert record["row_count"] == 0
    # The logged query is the one sent, UTC default included.
    assert json.loads(text["query_json"])["timezone"] == "UTC"


def test_ungrouped_all_null_row_logs_as_empty(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, {"data": [{"v.count": None}]})
    result = asyncio.run(server.load(MagicMock(), {"measures": ["v.count"]}))
    assert "note" in result
    [record] = _call_records(capsys)
    assert record["outcome"] == "empty"


@pytest.mark.parametrize(
    "data",
    [
        {"members": ["v.school"], "dataset": [["A"], ["B"]]},
        {"members": ["v.school"], "columns": [["A", "B"]]},
    ],
    ids=["compact", "columnar"],
)
def test_compact_and_columnar_load_log_their_row_count(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    data: dict[str, Any],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, {"data": data})
    asyncio.run(server.load(MagicMock(), {"dimensions": ["v.school"]}))
    [record] = _call_records(capsys)
    assert record["row_count"] == 2
    assert record["outcome"] == "ok"


@pytest.mark.parametrize(
    ("second_part", "outcome"),
    [([], "empty"), ([{"v.count": "3"}], "ok")],
    ids=["all-empty", "one-part-with-rows"],
)
def test_multi_query_load_is_empty_only_when_every_part_is(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    second_part: list[dict[str, Any]],
    outcome: str,
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(
        server,
        monkeypatch,
        {
            "queryType": "compareDateRangeQuery",
            "results": [
                {"data": []},
                {"data": second_part},
            ],
        },
    )
    asyncio.run(server.load(MagicMock(), {"measures": ["v.count"]}))
    [record] = _call_records(capsys)
    assert record["outcome"] == outcome


def test_load_never_logs_response_rows(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    marker = "ROW-MARKER-7f3c"
    _fake_cube(
        server,
        monkeypatch,
        {"data": [{"v.full_name": marker}, {"v.full_name": marker}]},
    )
    asyncio.run(server.load(MagicMock(), {"dimensions": ["v.full_name"]}))
    err = capsys.readouterr().err
    assert marker not in err
    parsed = [json.loads(line) for line in err.splitlines() if "cube_mcp_call" in line]
    [call] = [p for p in parsed if p["event"] == "cube_mcp_call"]
    [text] = [p for p in parsed if p["event"] == "cube_mcp_call_text"]
    assert call["row_count"] == 2
    assert marker not in json.dumps(text)


def test_tools_return_and_reuse_a_session_id(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, {"data": [], "cubes": []})
    ctx = MagicMock()
    first = asyncio.run(server.meta(ctx))
    second = asyncio.run(
        server.load(ctx, {"measures": ["v.count"]}, session_id=first["session_id"])
    )
    assert second["session_id"] == first["session_id"]
    records = _call_records(capsys)
    assert [r["session_id_minted"] for r in records] == [True, False]
    assert records[0]["session_id"] == records[1]["session_id"]


def test_invalid_session_id_is_never_logged(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, {"data": []})
    junk = "Student A asked about attendance"
    result = asyncio.run(
        server.load(MagicMock(), {"measures": ["v.count"]}, session_id=junk)
    )
    assert result["session_id"] != junk
    assert junk not in capsys.readouterr().err


def test_meta_cache_never_holds_a_session_id(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, {"cubes": [{"name": "v"}]})
    ctx = MagicMock()
    first = asyncio.run(server.meta(ctx))
    second = asyncio.run(server.meta(ctx, views=["v"]))
    third = asyncio.run(server.meta(ctx))
    assert len({first["session_id"], second["session_id"], third["session_id"]}) == 3
    for (_email, _scope), (_expires, payload) in server._meta_memory_cache.items():
        assert "session_id" not in payload
    for cache_file in tmp_path.glob("cube-meta-*.json"):
        assert (
            "session_id"
            not in json.loads(cache_file.read_text(encoding="utf-8"))["payload"]
        )


def test_error_before_email_is_recorded_and_reraised(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    missing = server.MissingUserEmailError("no email")

    def no_email() -> str:
        raise missing

    monkeypatch.setattr(server, "_get_user_email", no_email)
    with pytest.raises(server.MissingUserEmailError) as caught:
        asyncio.run(server.sql(MagicMock(), {"measures": ["v.count"]}))
    assert caught.value is missing
    [record] = _call_records(capsys)
    assert record["email"] is None
    assert record["outcome"] == "error"
    assert record["error_type"] == "MissingUserEmailError"


def test_cube_error_is_recorded_and_reraised(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)

    async def failing_request(*args: object, **kwargs: object) -> dict[str, Any]:
        del args, kwargs
        raise RuntimeError("Cube POST /load 400: Unknown member v.nope")

    monkeypatch.setattr(server, "_request", failing_request)
    with pytest.raises(RuntimeError, match="Unknown member"):
        asyncio.run(server.load(MagicMock(), {"measures": ["v.nope"]}))
    [record], _ = _logged(capsys)
    assert record["outcome"] == "error"
    assert record["error_type"] == "RuntimeError"
    assert record["members_referenced"] == ["v.nope"]


class _ErrorClient:
    """An httpx client answering every request with HTTP 500."""

    async def request(self, *args: object, **kwargs: object) -> Any:
        del args, kwargs
        return SimpleNamespace(status_code=500, text="boom STUDENT-MARKER")


def test_cube_error_splits_type_and_message(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    monkeypatch.setattr(server, "client", _ErrorClient())
    with pytest.raises(server.ToolError):
        asyncio.run(server.load(MagicMock(), {"measures": ["v.count"]}))
    [call], [text] = _logged(capsys)
    assert call["outcome"] == "error"
    assert call["error_type"] == "ToolError:500"
    assert "STUDENT-MARKER" in text["error_message"]
    assert "STUDENT-MARKER" not in json.dumps(call)


def test_tool_returns_result_when_emit_raises(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, {"data": [{"v.count": "3"}]})

    def broken_print(*args: object, **kwargs: object) -> None:
        raise OSError("stderr closed")

    monkeypatch.setattr("builtins.print", broken_print)
    result = asyncio.run(server.load(MagicMock(), {"measures": ["v.count"]}))
    assert result["data"] == [{"v.count": "3"}]


def test_tool_schemas_expose_the_new_optional_parameters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import inspect

    server = _load_server(monkeypatch)
    expected = {
        "meta": {"session_id"},
        "load": {"question", "session_id", "assumptions"},
        "sql": {"question", "session_id"},
    }
    for name, params in expected.items():
        signature = inspect.signature(getattr(server, name))
        for param in params:
            assert signature.parameters[param].default is None


def test_malformed_query_still_writes_both_lines(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)

    async def failing_request(*args: object, **kwargs: object) -> dict[str, Any]:
        del args, kwargs
        raise RuntimeError("Cube POST /load 400: bad query")

    monkeypatch.setattr(server, "_request", failing_request)
    for bad in (
        {"measures": 5},
        {"dimensions": True},
        {"timeDimensions": 1},
        {"measures": "v.x"},
    ):
        with pytest.raises(RuntimeError):
            asyncio.run(server.load(MagicMock(), bad))
        [record], [text] = _logged(capsys)
        assert record["outcome"] == "error"
        assert text["cube_request_id"] == record["cube_request_id"]
        # A non-list member field is skipped, never iterated character by
        # character.
        assert record["members_referenced"] is None
        assert isinstance(record["query_shape"], str)


SHAPE_EMAIL = "engineer@apps.teamschools.org"
SHAPE_CATALOG = {
    "cubes": [
        {
            "name": "v",
            "measures": [{"name": "v.count"}],
            "dimensions": [
                {"name": "v.student_number"},
                {"name": "v.birth_date", "meta": {"contains_pii": True}},
                {"name": "v.dates_academic_year", "meta": {"contains_pii": False}},
                {"name": "v.region", "meta": {"containsPii": False}},
                {"name": "v.flag_str", "meta": {"contains_pii": "false"}},
                {"name": "v.flag_zero", "meta": {"contains_pii": 0}},
            ],
            "segments": [],
        }
    ]
}


def test_query_shape_masks_by_tag(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    server._write_meta_cache(SHAPE_EMAIL, "all", SHAPE_CATALOG)
    query = {
        "measures": ["v.count"],
        "filters": [
            {
                "member": "v.student_number",
                "operator": "equals",
                "values": ["S1", "S2"],
            },
            {
                "member": "v.dates_academic_year",
                "operator": "equals",
                "values": ["2025"],
            },
            {
                "or": [
                    {"member": "v.region", "operator": "equals", "values": ["Camden"]},
                    {"member": "v.birth_date", "operator": "set"},
                ]
            },
        ],
        "timeDimensions": [
            {"dimension": "v.birth_date", "dateRange": ["2010-01-01", "2010-01-01"]}
        ],
        "order": {"v.count": "desc"},
        "limit": 10,
    }
    original = json.dumps(query, sort_keys=True)
    shape = json.loads(
        server._query_shape(query, server._pii_free_members(SHAPE_EMAIL))
    )
    assert shape["filters"][0]["values"] == ["[masked]", "[masked]"]
    assert shape["filters"][1]["values"] == ["2025"]
    assert shape["filters"][2]["or"][0]["values"] == ["Camden"]
    assert shape["timeDimensions"][0]["dateRange"] == "[masked]"
    assert shape["order"] == {"v.count": "desc"} and shape["limit"] == 10
    assert json.dumps(query, sort_keys=True) == original


def test_oversized_query_shape_falls_back_and_the_call_line_is_written(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    server._write_meta_cache(SHAPE_EMAIL, "all", SHAPE_CATALOG)
    query = {
        "measures": ["v.count"],
        "filters": [
            {
                "member": "v.dates_academic_year",
                "operator": "equals",
                "values": [f"{i:04d}" + "x" * 996 for i in range(100)],
            }
        ],
    }
    keep = server._pii_free_members(SHAPE_EMAIL)
    assert "v.dates_academic_year" in keep
    assert json.loads(server._query_shape(query, keep)) == {"query_shape": "[masked]"}
    monkeypatch.setattr(server, "_pii_free_members", lambda email: keep)
    _fake_cube(server, monkeypatch, {"data": [{"v.count": "1"}]})
    asyncio.run(server.load(MagicMock(), query))
    [call], _ = _logged(capsys)
    assert json.loads(call["query_shape"]) == {"query_shape": "[masked]"}


def test_query_shape_keeps_only_boolean_false(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    server._write_meta_cache(SHAPE_EMAIL, "all", SHAPE_CATALOG)
    query = {
        "filters": [
            {"member": "v.flag_str", "operator": "equals", "values": ["x"]},
            {"member": "v.flag_zero", "operator": "equals", "values": ["y"]},
        ]
    }
    shape = json.loads(
        server._query_shape(query, server._pii_free_members(SHAPE_EMAIL))
    )
    assert shape["filters"][0]["values"] == ["[masked]"]
    assert shape["filters"][1]["values"] == ["[masked]"]


def test_query_shape_masks_everything_without_a_fresh_catalog(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    query = {
        "filters": [
            {
                "member": "v.dates_academic_year",
                "operator": "equals",
                "values": ["2025"],
            }
        ]
    }

    def masked() -> bool:
        shape = json.loads(
            server._query_shape(query, server._pii_free_members(SHAPE_EMAIL))
        )
        return shape["filters"][0]["values"] == ["[masked]"]

    assert masked()  # nothing cached

    server._write_meta_cache(SHAPE_EMAIL, "all", SHAPE_CATALOG)
    assert not masked()  # control: a fresh catalog keeps the value

    # The logging path reads memory only: an expired entry masks, and the fresh
    # file on disk does not revive it.
    server._meta_memory_cache[(SHAPE_EMAIL, "all")] = (1, SHAPE_CATALOG)
    assert masked()

    server._write_meta_cache(SHAPE_EMAIL, "all", SHAPE_CATALOG)
    assert json.loads(server._query_shape(query, server._pii_free_members(None)))[
        "filters"
    ][0]["values"] == ["[masked]"]


def test_query_shape_tolerates_malformed_queries(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    server._write_meta_cache(SHAPE_EMAIL, "all", SHAPE_CATALOG)
    keep = server._pii_free_members(SHAPE_EMAIL)

    def shape(query: dict[str, Any]) -> dict[str, Any]:
        out = server._query_shape(query, keep)
        assert isinstance(out, str)
        return json.loads(out)

    assert (
        shape({"filters": {"member": "v.student_number", "values": ["S1"]}})["filters"]
        == "[masked]"
    )
    assert shape({"filters": [1, "x"]})["filters"] == ["[masked]", "[masked]"]
    assert (
        shape({"filters": [{"member": "v.student_number", "values": "S1"}]})["filters"][
            0
        ]["values"]
        == "[masked]"
    )
    assert (
        shape({"timeDimensions": [{"dimension": "v.birth_date", "dateRange": 5}]})[
            "timeDimensions"
        ][0]["dateRange"]
        == "[masked]"
    )
    assert shape({"timeDimensions": 1})["timeDimensions"] == "[masked]"
    assert shape({"timeDimensions": ["2010-01-01"]})["timeDimensions"] == ["[masked]"]
    assert server._query_shape(None, keep) is None


LEAK_QUERIES = {
    "S-LEAK-1": {
        "filters": [
            {"member": "v.student_number", "operator": "equals", "value": "S-LEAK-1"}
        ]
    },
    "S-LEAK-2": {
        "filters": [
            {
                "member": {"expression": "student_number = 'S-LEAK-2'"},
                "operator": "set",
            }
        ],
        "dimensions": [{"expression": "student_number = 'S-LEAK-2'"}],
        "order": {"v.count": "S-LEAK-2"},
    },
    "S-LEAK-3": {
        "timeDimensions": [{"dimension": "v.birth_date", "date_range": ["S-LEAK-3"]}]
    },
    "S-LEAK-4": {"subqueryJoins": [{"sql": "select 1 where id = 'S-LEAK-4'"}]},
}


@pytest.mark.parametrize("marker", sorted(LEAK_QUERIES))
@pytest.mark.parametrize("seeded", [False, True])
def test_query_shape_never_carries_an_unlisted_key_value(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, marker: str, seeded: bool
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    if seeded:
        server._write_meta_cache(SHAPE_EMAIL, "all", SHAPE_CATALOG)
    shape = server._query_shape(
        LEAK_QUERIES[marker], server._pii_free_members(SHAPE_EMAIL)
    )
    assert isinstance(shape, str)
    assert marker not in shape


def test_query_shape_masks_compare_range_nested_and_dimension_filters(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    server._write_meta_cache(SHAPE_EMAIL, "all", SHAPE_CATALOG)
    keep = server._pii_free_members(SHAPE_EMAIL)
    query = {
        "filters": [
            {
                "and": [
                    {"and": [{"member": "v.student_number", "values": ["S-NEST"]}]},
                    {"dimension": "v.student_number", "values": ["S-DIM"]},
                    {"dimension": "v.region", "values": ["Newark"]},
                ]
            }
        ],
        "timeDimensions": [
            {
                "dimension": "v.birth_date",
                "compareDateRange": ["S-CMP", "S-CMP"],
            }
        ],
    }
    out = server._query_shape(query, keep)
    assert "S-NEST" not in out and "S-DIM" not in out and "S-CMP" not in out
    shape = json.loads(out)
    inner = shape["filters"][0]["and"]
    assert inner[2]["values"] == ["Newark"]
    assert shape["timeDimensions"][0]["compareDateRange"] == "[masked]"


def test_query_shape_keeps_allowlisted_values(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    server._write_meta_cache(SHAPE_EMAIL, "all", SHAPE_CATALOG)
    keep = server._pii_free_members(SHAPE_EMAIL)
    query = {
        "measures": ["v.count"],
        "dimensions": ["v.region"],
        "order": {"v.count": "desc"},
        "limit": 10,
        "timezone": "America/New_York",
        "timeDimensions": [
            {
                "dimension": "v.dates_academic_year",
                "granularity": "month",
                "dateRange": ["2025-01-01", "2025-12-31"],
            }
        ],
        "filters": [{"member": "v.region", "operator": "equals", "values": ["Camden"]}],
    }
    shape = json.loads(server._query_shape(query, keep))
    assert shape == query


def test_query_shape_fallback_never_returns_raw_values(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(server, "_mask_filter", boom)
    out = server._query_shape(
        {"filters": [{"member": "v.student_number", "values": ["S-BOOM"]}]},
        frozenset(),
    )
    assert isinstance(out, str) and "S-BOOM" not in out
    assert isinstance(server._query_shape("S-BOOM", frozenset()), str)  # type: ignore[arg-type]
    assert "S-BOOM" not in server._query_shape("S-BOOM", frozenset())  # type: ignore[arg-type]


ROUND2_LEAKS = {
    "S-LEAK-J": {
        "filters": [
            {
                "member": "v.region",
                "dimension": "v.student_number",
                "operator": "equals",
                "values": ["S-LEAK-J"],
            }
        ]
    },
    "S-LEAK-I": {
        "filters": [
            {
                "member": "v.region",
                "operator": "equals",
                "values": [{"student_number": "S-LEAK-I"}],
            }
        ]
    },
    "S-LEAK-O": {
        "timeDimensions": [
            {
                "dimension": "v.dates_academic_year",
                "dateRange": {"x": "S-LEAK-O"},
                "compareDateRange": [{"x": "S-LEAK-O"}],
            }
        ]
    },
    "S-LEAK-N": {
        "measures": ["count where id = 'S-LEAK-N'"],
        "dimensions": ["v.region", "x = 'S-LEAK-N'"],
        "segments": ["S-LEAK-N"],
        "order": {"x = 'S-LEAK-N'": "asc", "v.count": "desc"},
        "filters": [
            {"member": "x = 'S-LEAK-N'", "operator": "equals", "values": ["S-LEAK-N"]}
        ],
        "timeDimensions": [{"dimension": "S-LEAK-N", "dateRange": "S-LEAK-N"}],
    },
    "S-LEAK-P": {
        "filters": [{"member": "v.region", "operator": "S-LEAK-P", "values": ["a"]}],
        "timeDimensions": [{"dimension": "v.region", "granularity": "S-LEAK-P"}],
        "timezone": "S-LEAK-P",
        "responseFormat": "S-LEAK-P",
    },
    "S-LEAK-K": {
        "S-LEAK-K": 1,
        "filters": [{"S-LEAK-K": 1}],
        "timeDimensions": [{"S-LEAK-K": 1}],
    },
}


@pytest.mark.parametrize("marker", sorted(ROUND2_LEAKS))
@pytest.mark.parametrize("seeded", [False, True])
def test_query_shape_closes_the_remaining_literal_paths(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, marker: str, seeded: bool
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    if seeded:
        server._write_meta_cache(SHAPE_EMAIL, "all", SHAPE_CATALOG)
    shape = server._query_shape(
        ROUND2_LEAKS[marker], server._pii_free_members(SHAPE_EMAIL)
    )
    assert isinstance(shape, str)
    assert marker not in shape


def test_query_shape_counts_dropped_keys(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    shape = json.loads(
        server._query_shape(
            {
                "measures": ["v.count"],
                "a": 1,
                "b": 2,
                "filters": [{"member": "v.region", "x": 1}],
                "timeDimensions": [{"dimension": "v.region", "y": 1}],
            },
            frozenset(),
        )
    )
    assert shape["[masked_keys]"] == 2
    assert shape["filters"][0]["[masked_keys]"] == 1
    assert shape["timeDimensions"][0]["[masked_keys]"] == 1
    assert "a" not in shape and "x" not in shape["filters"][0]


def test_query_shape_keeps_allowed_names_and_enums(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    query = {
        "measures": ["v.count"],
        "timezone": "America/New_York",
        "responseFormat": "compact",
        "filters": [{"member": "v.region", "operator": "equals", "values": ["x"]}],
        "timeDimensions": [{"dimension": "v.region", "granularity": "month"}],
    }
    shape = json.loads(server._query_shape(query, frozenset()))
    assert shape["measures"] == ["v.count"]
    assert shape["timezone"] == "America/New_York"
    assert shape["responseFormat"] == "compact"
    assert shape["filters"][0]["operator"] == "equals"
    assert shape["filters"][0]["values"] == ["[masked]"]
    assert shape["timeDimensions"][0]["granularity"] == "month"


def test_call_line_gates_referenced_member_names(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, {"data": [{"v.count": "1"}]})
    asyncio.run(
        server.load(
            MagicMock(),
            {
                "measures": ["v.count"],
                "dimensions": ["v.region", "x = 'S-LEAK-N'", "v.region\n"],
                "filters": [
                    {"member": "x = 'S-LEAK-N'", "operator": "set"},
                    {"or": [{"dimension": "y = 'S-LEAK-N'", "operator": "set"}]},
                ],
                "order": {"x = 'S-LEAK-N'": "asc", "v.count": "desc"},
            },
        )
    )
    [call], _ = _logged(capsys)
    assert "S-LEAK-N" not in json.dumps(call)
    assert call["members_referenced"] == ["v.count", "v.region"]
    assert call["views_referenced"] == ["v"]


def test_call_line_drops_everything_when_no_name_is_valid(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, {"data": []})
    asyncio.run(server.load(MagicMock(), {"dimensions": ["x = 'S-LEAK-N'"]}))
    [call], _ = _logged(capsys)
    assert call["members_referenced"] is None
    assert call["views_referenced"] is None


def test_meta_call_line_gates_view_names(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, {"cubes": []})
    asyncio.run(server.meta(MagicMock(), views=["ok_view", "bad view 'S-LEAK-V'"]))
    [call], _ = _logged(capsys)
    assert "S-LEAK-V" not in json.dumps(call)
    assert call["views_referenced"] == ["ok_view"]


def test_query_shape_trailing_newline_name_is_masked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    shape = json.loads(server._query_shape({"dimensions": ["v.region\n"]}, frozenset()))
    assert shape["dimensions"] == ["[masked]"]


def test_query_shape_is_valid_json_with_nan_values(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    server._write_meta_cache(SHAPE_EMAIL, "all", SHAPE_CATALOG)
    keep = server._pii_free_members(SHAPE_EMAIL)
    out = server._query_shape(
        {
            "filters": [
                {
                    "member": "v.region",
                    "operator": "equals",
                    "values": [float("nan"), float("inf"), 1.5],
                }
            ]
        },
        keep,
    )

    def reject(token: str) -> None:
        raise ValueError(token)

    shape = json.loads(out, parse_constant=reject)
    assert shape["filters"][0]["values"] == ["[masked]", "[masked]", 1.5]


def test_load_call_line_never_holds_an_untagged_value(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    server._write_meta_cache(SHAPE_EMAIL, "all", SHAPE_CATALOG)
    _fake_cube(server, monkeypatch, {"data": [{"v.count": "1"}]})
    asyncio.run(
        server.load(
            MagicMock(),
            {
                "measures": ["v.count"],
                "filters": [
                    {
                        "member": "v.student_number",
                        "operator": "equals",
                        "values": ["S-MARKER-9"],
                    }
                ],
            },
        )
    )
    [call], [text] = _logged(capsys)
    assert "S-MARKER-9" not in json.dumps(call)
    assert "S-MARKER-9" in text["query_json"]


def test_cancelled_call_logs_a_stable_message(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)

    async def run() -> None:
        async with server._recorded(MagicMock(), "load", session_id=None, query={}):
            raise asyncio.CancelledError("Cancelled by cancel scope 7f0011223344")

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(run())
    [record], [text] = _logged(capsys)
    assert record["outcome"] == "error"
    assert record["error_type"] == "CancelledError"
    assert text["error_message"] == "cancelled"


def _call_each_tool(server: ModuleType, tool: str) -> Any:
    ctx = MagicMock()
    query = {"measures": ["v.count"]}
    calls: dict[str, Any] = {
        "meta": lambda: server.meta(ctx),
        "load": lambda: server.load(ctx, query),
        "sql": lambda: server.sql(ctx, query),
        "dry_run": lambda: server.dry_run(ctx, query),
        "cubesql": lambda: server.cubesql(ctx, "SELECT 1"),
        "convert_query": lambda: server.convert_query(ctx, "SELECT 1"),
        "graphql_to_json": lambda: server.graphql_to_json(ctx, "{ x }"),
    }
    return asyncio.run(calls[tool]())


_TOOL_BODIES: dict[str, Any] = {
    "meta": {"cubes": []},
    "load": {"data": [{"v.count": "1"}]},
    "sql": {"sql": {"sql": ["SELECT 1", []]}},
    "dry_run": {"transformedQueries": []},
    "cubesql": CUBESQL_STREAM,
    "convert_query": {"query": {"measures": ["v.m"]}},
    "graphql_to_json": {"jsonQuery": {"measures": ["v.m"]}},
}


@pytest.mark.parametrize(
    "tool",
    [
        "meta",
        "load",
        "sql",
        "dry_run",
        "cubesql",
        "convert_query",
        "graphql_to_json",
    ],
)
def test_every_tool_writes_both_lines(
    tool: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, _TOOL_BODIES[tool])
    _call_each_tool(server, tool)
    [call], [text] = _logged(capsys)
    assert call["tool"] == text["tool"] == tool
    assert call["cube_request_id"] == text["cube_request_id"]
    assert call["outcome"] == "ok"
    assert call["email"] == "engineer@apps.teamschools.org"
    assert call["response_bytes"] > 0


def test_session_id_returned_only_where_the_model_reads_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    ctx = MagicMock()
    for tool in ("meta", "load", "dry_run", "cubesql"):
        _fake_cube(server, monkeypatch, _TOOL_BODIES[tool])
        assert "session_id" in _call_each_tool(server, tool), tool
    for tool in ("sql", "convert_query", "graphql_to_json"):
        _fake_cube(server, monkeypatch, _TOOL_BODIES[tool])
        assert "session_id" not in _call_each_tool(server, tool), tool
    _fake_cube(server, monkeypatch, {"sql": {"sql": "SELECT 1"}})
    out = asyncio.run(server.sql(ctx, "SELECT 1"))
    assert "session_id" not in out
    out = asyncio.run(server.sql(ctx, {"measures": ["v.count"]}))
    assert "session_id" not in out


def test_text_input_tools_log_text_and_no_shape(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    ctx = MagicMock()
    _fake_cube(server, monkeypatch, CUBESQL_STREAM)
    asyncio.run(server.cubesql(ctx, "SELECT 1"))
    _fake_cube(server, monkeypatch, {"sql": {"sql": "SELECT 1"}})
    asyncio.run(server.sql(ctx, "SELECT 1"))
    calls, texts = _logged(capsys)
    assert [c["tool"] for c in calls] == ["cubesql", "sql"]
    for call, text in zip(calls, texts, strict=True):
        assert text["query_json"] == "SELECT 1"
        assert call["query_shape"] is None
        assert call["members_referenced"] is None
        assert call["views_referenced"] is None


def test_convert_tools_take_members_from_the_returned_query(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    ctx = MagicMock()
    _fake_cube(server, monkeypatch, {"query": {"measures": ["v.m"]}})
    asyncio.run(server.convert_query(ctx, "SELECT-MARKER"))
    _fake_cube(server, monkeypatch, {"jsonQuery": {"measures": ["v.m"]}})
    asyncio.run(server.graphql_to_json(ctx, "{ gql_marker }"))
    calls, texts = _logged(capsys)
    for call in calls:
        assert call["members_referenced"] == ["v.m"]
        assert call["views_referenced"] == ["v"]
    assert texts[0]["query_json"] == "SELECT-MARKER"
    assert texts[1]["query_json"] == "{ gql_marker }"


def test_convert_tools_log_no_query_on_failure_or_non_dict(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    ctx = MagicMock()
    _fake_cube(server, monkeypatch, {"query": ["not", "a", "dict"]})
    asyncio.run(server.convert_query(ctx, "SELECT 1"))
    _fake_cube(server, monkeypatch, {"jsonQuery": None})
    with pytest.raises(server.ToolError):
        asyncio.run(server.graphql_to_json(ctx, "{ nope"))
    calls, _ = _logged(capsys)
    assert [c["members_referenced"] for c in calls] == [None, None]
    assert calls[1]["outcome"] == "error"


def test_graphql_variables_are_not_logged(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, {"jsonQuery": {"measures": ["v.m"]}})
    asyncio.run(
        server.graphql_to_json(
            MagicMock(), "{ x }", variables={"who": "VAR-MARKER"}, question="Q"
        )
    )
    assert "VAR-MARKER" not in capsys.readouterr().err


def test_cubesql_logs_rows_and_empty(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    ctx = MagicMock()
    _fake_cube(server, monkeypatch, CUBESQL_STREAM)
    asyncio.run(server.cubesql(ctx, "SELECT 1"))
    _fake_cube(server, monkeypatch, '{"schema":[]}\n{"data":[]}\n')
    asyncio.run(server.cubesql(ctx, "SELECT 1"))
    calls, _ = _logged(capsys)
    assert calls[0]["row_count"] == 3
    assert calls[0]["outcome"] == "ok"
    assert calls[1]["row_count"] == 0
    assert calls[1]["outcome"] == "empty"


def test_meta_views_gate_skips_non_str_entries(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    row = server._CallRecord(
        tool="meta",
        session_id="1b4e28ba-2fa1-11d2-883f-0016d3cca427",
        session_id_minted=False,
        views=["ok_view", 5, None],
    ).call_row()
    assert row["views_referenced"] == ["ok_view"]


def test_cubesql_timeout_logs_cube_timeout_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, '{"error":"Continue wait"}')  # pyright: ignore[reportArgumentType]
    monkeypatch.setattr(server, "TIMEOUT_SECONDS", 0)
    with pytest.raises(server.ToolError, match="did not complete"):
        asyncio.run(server.cubesql(MagicMock(), "SELECT 1"))
    [call], _ = _logged(capsys)
    assert call["error_type"] == "CubeTimeoutError"
    assert call["outcome"] == "error"


def test_cubesql_cube_error_logs_error_outcome(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, '{"error":"Table not found"}\n')  # pyright: ignore[reportArgumentType]
    with pytest.raises(server.ToolError, match="Table not found"):
        asyncio.run(server.cubesql(MagicMock(), "SELECT 1"))
    [call], _ = _logged(capsys)
    assert call["outcome"] == "error"


def test_blank_question_through_load_is_not_a_question(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, {"data": []})
    asyncio.run(server.load(MagicMock(), {"measures": ["v.count"]}, question="   "))
    [call], _ = _logged(capsys)
    assert call["has_question"] is False


def test_text_line_keeps_non_ascii_query_text_unescaped(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, {"data": []})
    query = {
        "measures": ["v.count"],
        "filters": [
            {"member": "v.name", "operator": "equals", "values": ["Jos\u00e9"]}
        ],
    }
    asyncio.run(server.load(MagicMock(), query, question="Q"))
    _, [text] = _logged(capsys)
    assert "Jos\u00e9" in text["query_json"]
    assert "\\u00e9" not in text["query_json"]


def test_response_bytes_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _load_server(monkeypatch)
    circular: dict[str, Any] = {}
    circular["self"] = circular
    assert server._response_bytes(circular) is None
    assert server._response_bytes({"a": 1}) == len(b'{"a": 1}')


def test_new_tool_parameters_default_to_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import inspect

    server = _load_server(monkeypatch)
    for name in ("dry_run", "cubesql", "convert_query", "graphql_to_json", "sql"):
        parameters = inspect.signature(getattr(server, name)).parameters
        for param in ("question", "session_id"):
            assert parameters[param].default is None, (name, param)


def test_recorded_tools_carry_the_recording_paragraph(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    descriptions = _tool_descriptions(server)
    for name in ("sql", "dry_run", "cubesql", "convert_query", "graphql_to_json"):
        assert "Every call is recorded for the data team" in descriptions[name], name
    assert "This response carries a `session_id`" in descriptions["meta"]


def test_query_shape_keeps_every_operator_the_load_docstring_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    doc = server.load.__doc__
    section = doc.split("Any member:", 1)[1].split('`equals "null"`', 1)[0]
    operators = re.findall(r"`(\w+)`", section)
    assert {"in", "notIn", "onTheDate", "measureFilter"} <= set(operators)
    for op in operators:
        shape = json.loads(
            server._query_shape(
                {"filters": [{"member": "v.count", "operator": op}]}, frozenset()
            )
        )
        assert shape["filters"][0]["operator"] == op, op


def test_query_shape_keeps_cache_mode_enum(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    for mode in (
        "stale-if-slow",
        "stale-while-revalidate",
        "must-revalidate",
        "no-cache",
    ):
        shape = json.loads(server._query_shape({"cacheMode": mode}, frozenset()))
        assert shape == {"cacheMode": mode}
    shape = json.loads(server._query_shape({"cacheMode": "S1"}, frozenset()))
    assert shape == {"cacheMode": "[masked]"}


def test_query_shape_collapses_a_long_values_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    keep = frozenset({"v.region"})

    def values_of(member: str, n: int) -> Any:
        query = {"filters": [{"member": member, "operator": "in", "values": ["x"] * n}]}
        shape = json.loads(server._query_shape(query, keep))
        return shape["filters"][0]["values"]

    assert values_of("v.region", 100) == ["x"] * 100
    assert values_of("v.region", 30000) == "[30000 values]"
    assert values_of("v.other", 30000) == "[30000 values]"
    assert values_of("v.other", 3) == ["[masked]"] * 3


def test_log_lines_keep_non_ascii_text_unescaped(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, {"data": [{"v.count": "1"}]})
    asyncio.run(
        server.load(MagicMock(), {"measures": ["v.count"]}, question="¿Cuántos niños?")
    )
    err = capsys.readouterr().err
    assert "¿Cuántos niños?" in err
    assert "\\u" not in err


def test_pii_free_members_reads_only_the_memory_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    server._write_meta_cache(SHAPE_EMAIL, "all", SHAPE_CATALOG)
    assert "v.dates_academic_year" in server._pii_free_members(SHAPE_EMAIL)

    def no_disk(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("logging path read the meta cache")

    monkeypatch.setattr(server, "_read_meta_cache", no_disk)
    assert "v.dates_academic_year" in server._pii_free_members(SHAPE_EMAIL)
    server._meta_memory_cache[(SHAPE_EMAIL, "all")] = (1, SHAPE_CATALOG)
    assert server._pii_free_members(SHAPE_EMAIL) == frozenset()


def test_failed_call_row_still_writes_a_fallback_call_line(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    server = _stdio_server(monkeypatch, tmp_path)
    _fake_cube(server, monkeypatch, {"data": [{"v.count": "1"}]})

    def boom(self: Any) -> None:
        raise ValueError("boom")

    monkeypatch.setattr(server._CallRecord, "call_row", boom)
    asyncio.run(server.load(MagicMock(), {"measures": ["v.count"]}))
    calls, texts = _logged(capsys)
    assert len(calls) == 1 and len(texts) == 1
    assert calls[0] == {
        "event": "cube_mcp_call",
        "severity": "INFO",
        "cube_request_id": texts[0]["cube_request_id"],
        "ts": texts[0]["ts"],
        "tool": "load",
        "session_id": texts[0]["session_id"],
        "outcome": "log_error",
        "error_type": "ValueError",
        "server_sha": server.SERVER_SHA,
    }
    assert set(calls[0]) - CALL_RECORD_ENVELOPE <= set(server.CALL_RECORD_FIELDS)


def test_timeout_logs_cube_timeout_error_and_stays_a_tool_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import httpx

    server = _stdio_server(monkeypatch, tmp_path)

    class SlowClient:
        async def request(self, *args: Any, **kwargs: Any) -> httpx.Response:
            del args, kwargs
            await asyncio.sleep(5)
            raise AssertionError("deadline not enforced")

    monkeypatch.setattr(server, "client", SlowClient())
    monkeypatch.setattr(server, "TIMEOUT_SECONDS", 0.05)
    with pytest.raises(server.ToolError, match="did not complete"):
        asyncio.run(server.load(MagicMock(), {"measures": ["x.count"]}))
    calls, _ = _logged(capsys)
    assert calls[0]["error_type"] == "CubeTimeoutError"


def test_row_count_is_null_without_recognizable_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = _load_server(monkeypatch)
    assert server._load_summary({"annotation": {}})["row_count"] is None
    assert server._load_summary({"data": "nope"})["row_count"] is None
    assert server._load_summary({"data": []})["row_count"] == 0
    assert server._load_summary({"data": [{"a": 1}]})["row_count"] == 1
