from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

# trunk-ignore(pyright/reportMissingImports): registered by conftest.py
from cube_match import warehouse

NOW = datetime(2026, 12, 17, 15, 0, tzinfo=UTC)


class FakeClient:
    """Answers each query with canned rows; `__TABLES__` reads with fixed times."""

    def __init__(self, rows=None, modified_minutes_ago=60):
        self.rows = rows or [{"k": "a", "value": 1.0}]
        self.minutes = modified_minutes_ago
        self.queries = []

    def query(self, sql):
        self.queries.append(sql)
        if "__TABLES__" in sql:
            stamp = NOW - timedelta(minutes=self.minutes)
            ms = int(stamp.timestamp() * 1000)
            rows = [{"table_id": "t", "last_modified_time": ms}]
        else:
            rows = self.rows
        return SimpleNamespace(
            result=lambda: [dict(r) for r in rows],
            total_bytes_billed=1024,
            referenced_tables=[
                SimpleNamespace(dataset_id="kipptaf_marts", table_id="base_table")
            ],
        )


def test_run_returns_rows_and_bytes():
    wh = warehouse.Warehouse(client=FakeClient())
    out = wh.run("SELECT 1")
    assert out.rows == [{"k": "a", "value": 1.0}]
    assert out.bytes_billed == 1024


def test_tables_in_finds_both_sides():
    sql = (
        "WITH dash AS (SELECT * FROM kipptaf_tableau.rpt_tableau__dibels_dashboard), "
        "cube_side AS (SELECT * FROM `teamster-332318`.kipptaf_marts.fct_x)"
    )
    tables = warehouse.Warehouse(client=FakeClient()).tables_in(sql)
    assert set(tables) == {
        "kipptaf_tableau.rpt_tableau__dibels_dashboard",
        "kipptaf_marts.fct_x",
    }


def _queries_run(minutes_ago):
    client = FakeClient(modified_minutes_ago=minutes_ago)
    wh = warehouse.Warehouse(client=client)
    warehouse.run_settled(wh, "SELECT * FROM kipptaf_marts.t", now=lambda: NOW)
    return [q for q in client.queries if "__TABLES__" not in q]


def test_run_settled_reruns_once_after_recent_write():
    assert len(_queries_run(minutes_ago=2)) == 2


def test_run_settled_runs_once_when_tables_are_quiet():
    assert len(_queries_run(minutes_ago=10)) == 1


def test_run_reports_the_base_tables_bigquery_read():
    out = warehouse.Warehouse(client=FakeClient()).run(
        "SELECT * FROM kipptaf_tableau.v"
    )
    assert out.tables == ["kipptaf_marts.base_table"]


def test_run_settled_checks_base_tables_behind_a_view():
    client = FakeClient(modified_minutes_ago=2)
    wh = warehouse.Warehouse(client=client)
    warehouse.run_settled(
        wh, "SELECT * FROM kipptaf_tableau.some_view", now=lambda: NOW
    )
    tables_queries = [q for q in client.queries if "__TABLES__" in q]
    assert any("base_table" in q for q in tables_queries)
