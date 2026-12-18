import base64
import hashlib
import hmac
import json
import urllib.parse

import pytest

# trunk-ignore(pyright/reportMissingImports): registered by conftest.py
from cube_match import cube


class FakeFetch:
    """Answers each Cube call with the next canned reply, keeping the requests."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, body))
        return self.replies.pop(0)


def _sql_reply(sql, params, rollups=()):
    return {
        "sql": {
            "sql": [sql, params],
            "preAggregations": [{"tableName": r} for r in rollups],
        }
    }


def _query_of(call):
    url = call[1]
    return json.loads(urllib.parse.unquote(url.split("query=", 1)[1]))


def _client(fetch):
    return cube.Cube(
        "https://cube.example/cubejs-api/v1",
        "s3cret",
        "analyst@example.org",
        fetch=fetch,
        sleep=lambda s: None,
    )


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def test_token_is_a_standard_hs256_jwt_carrying_email_and_expiry():
    token = cube.mint_token("s3cret", "analyst@example.org", now=1000)
    head, body, sig = token.split(".")
    signed = hmac.new(b"s3cret", f"{head}.{body}".encode(), hashlib.sha256).digest()
    assert sig == _b64(signed)
    pad = "=" * (-len(head) % 4)
    assert json.loads(base64.urlsafe_b64decode(head + pad)) == {
        "alg": "HS256",
        "typ": "JWT",
    }
    payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    assert payload["email"] == "analyst@example.org"
    assert payload["exp"] - payload["iat"] == 300


def test_bind_skips_question_marks_inside_quotes():
    assert cube.bind("a = ? AND b = '?'", ["x"]) == "a = 'x' AND b = '?'"


def test_bind_refuses_count_mismatch():
    with pytest.raises(cube.CubeError):
        cube.bind("a = ? AND b = ?", ["x"])


def test_compile_drops_limit():
    fetch = FakeFetch([_sql_reply("SELECT 1 FROM t WHERE a = ? LIMIT 10000", [3])])
    compiled = _client(fetch).compile({"measures": ["v.m"]})
    assert compiled.sql == "SELECT 1 FROM t WHERE a = 3"
    assert compiled.rollups == []


def test_compile_retries_without_rollup():
    fetch = FakeFetch(
        [
            _sql_reply("SELECT 1 FROM rollup_x", [], rollups=["rollup_x"]),
            _sql_reply("SELECT 1 FROM t", []),
        ]
    )
    compiled = _client(fetch).compile({"measures": ["v.m"]}, raw_member="v.key")
    second = _query_of(fetch.calls[1])
    assert {"member": "v.key", "operator": "set"} in second["filters"]
    assert compiled.rollups == []
    assert compiled.sql == "SELECT 1 FROM t"


def test_compile_reports_rollup_it_cannot_avoid():
    fetch = FakeFetch(
        [
            _sql_reply("SELECT 1 FROM r", [], rollups=["r"]),
            _sql_reply("SELECT 1 FROM r", [], rollups=["r"]),
        ]
    )
    compiled = _client(fetch).compile({"measures": ["v.m"]}, raw_member="v.key")
    assert compiled.rollups == ["r"]


def test_continue_wait_is_polled():
    fetch = FakeFetch(
        [
            {"error": "Continue wait"},
            {"data": [{"v.m": 1}], "lastRefreshTime": "2026-12-17T10:00:00.000Z"},
        ]
    )
    loaded = _client(fetch).load({"measures": ["v.m"]})
    assert loaded.rows == [{"v.m": 1}]
    assert loaded.last_refresh is not None


def test_authorization_is_the_raw_token():
    fetch = FakeFetch([{"cubes": []}])
    _client(fetch).members()
    assert not fetch.calls[0][2]["Authorization"].startswith("Bearer")


def test_members_carry_kind_and_definition_text():
    fetch = FakeFetch(
        [
            {
                "cubes": [
                    {
                        "name": "v",
                        "measures": [
                            {"name": "v.m", "type": "number", "sql": "COUNT(x)"}
                        ],
                        "dimensions": [{"name": "v.d", "type": "string"}],
                    }
                ]
            }
        ]
    )
    members = _client(fetch).members()
    assert members["v.m"]["kind"] == "measure"
    assert members["v.m"]["sql_text"] == "COUNT(x)"
    assert members["v.d"]["kind"] == "dimension"


def test_alias_matches_cube_output_columns():
    assert cube.alias("student_assessment_goals_view.region_name") == (
        "student_assessment_goals_view__region_name"
    )


def test_refuses_plain_http_off_loopback():
    with pytest.raises(cube.CubeError):
        cube.Cube("http://cube.example/api", "s", "e@x.org")


def test_member_fingerprint_follows_the_compiled_sql():
    a = _client(FakeFetch([_sql_reply("SELECT COUNT(x) FROM t", [])]))
    b = _client(FakeFetch([_sql_reply("SELECT COUNT(x)  FROM t", [])]))
    c = _client(FakeFetch([_sql_reply("SELECT COUNT(y) FROM t", [])]))
    fa = a.member_fingerprint("v.m", "measure")
    assert fa == b.member_fingerprint("v.m", "measure")
    assert fa != c.member_fingerprint("v.m", "measure")


def test_member_fingerprint_asks_for_a_dimension_as_a_dimension():
    fetch = FakeFetch([_sql_reply("SELECT d FROM t", [])])
    _client(fetch).member_fingerprint("v.d", "dimension")
    assert _query_of(fetch.calls[0]) == {"dimensions": ["v.d"]}


def test_load_reads_rollup_build_time_not_cache_time():
    fetch = FakeFetch(
        [
            {
                "data": [],
                "lastRefreshTime": "2026-12-17T12:00:00.000Z",
                "usedPreAggregations": {
                    "r1": {"lastUpdatedAt": 1797400000000},
                    "r2": {"lastUpdatedAt": 1797300000000},
                },
            }
        ]
    )
    loaded = _client(fetch).load({"measures": ["v.m"]})
    assert loaded.rollups == ["r1", "r2"]
    assert loaded.rollup_refreshed.timestamp() == 1797300000


def test_load_asks_for_more_rows_than_cubes_default_and_flags_a_capped_answer():
    fetch = FakeFetch([{"data": [{"v.m": 1}]}])
    loaded = _client(fetch).load({"measures": ["v.m"]})
    assert fetch.calls[0][3]["query"]["limit"] == cube.LOAD_LIMIT
    assert loaded.capped is False
    fetch = FakeFetch([{"data": [{"v.m": 1}] * cube.LOAD_LIMIT}])
    assert _client(fetch).load({"measures": ["v.m"]}).capped is True


def test_members_mark_which_sit_on_a_view():
    fetch = FakeFetch(
        [
            {
                "cubes": [
                    {"name": "v", "type": "view", "measures": [{"name": "v.m"}]},
                    {"name": "c", "type": "cube", "measures": [{"name": "c.m"}]},
                ]
            }
        ]
    )
    members = _client(fetch).members()
    assert members["v.m"]["view"] is True
    assert members["c.m"]["view"] is False


def test_client_names_the_host_it_queries():
    assert _client(FakeFetch([])).host == "cube.example"
