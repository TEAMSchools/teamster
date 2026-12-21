import re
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
        if "TABLE_STORAGE" in sql:
            stamp = NOW - timedelta(minutes=self.minutes)
            names = re.findall(r"'([a-z_]+)\.([a-z_]+)'", sql)
            rows = [
                {
                    "table_schema": ds,
                    "table_name": t,
                    "storage_last_modified_time": stamp,
                }
                for ds, t in names
            ]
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
    client = MetadataClient(minutes=minutes_ago)
    wh = warehouse.Warehouse(client=client, clock=lambda: NOW)
    warehouse.run_settled(wh, "SELECT * FROM kipptaf_marts.t", now=lambda: NOW)
    return client.queries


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
    client = MetadataClient(minutes=2)
    wh = warehouse.Warehouse(client=client, clock=lambda: NOW)
    warehouse.run_settled(
        wh, "SELECT * FROM kipptaf_tableau.some_view", now=lambda: NOW
    )
    assert any("base_table" in ref for ref in client.lookups)


class MetadataClient(FakeClient):
    """Answers table metadata through the API, which bills nothing."""

    def __init__(self, minutes=60):
        super().__init__(modified_minutes_ago=minutes)
        self.lookups = []

    def get_table(self, ref):
        self.lookups.append(ref)
        stamp = None if ref.endswith(".b") else NOW - timedelta(minutes=self.minutes)
        return SimpleNamespace(modified=stamp)


def test_modified_reads_table_metadata_and_runs_no_query():
    client = MetadataClient()
    wh = warehouse.Warehouse(client=client, clock=lambda: NOW)
    out = wh.modified(["kipptaf_marts.a", "kipptaf_students.b"])
    assert client.queries == []
    assert out == {"kipptaf_marts.a": NOW - timedelta(minutes=60)}


def test_modified_is_cached_for_a_minute():
    client = MetadataClient()
    now = [NOW]
    wh = warehouse.Warehouse(client=client, clock=lambda: now[0])
    wh.modified(["kipptaf_marts.a"])
    wh.modified(["kipptaf_marts.a"])
    assert len(client.lookups) == 1
    now[0] = NOW + timedelta(seconds=61)
    wh.modified(["kipptaf_marts.a"])
    assert len(client.lookups) == 2
