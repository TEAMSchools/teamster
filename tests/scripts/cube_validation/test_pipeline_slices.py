import hashlib
import json
from dataclasses import asdict, replace
from datetime import UTC, datetime
from types import SimpleNamespace

# trunk-ignore(pyright/reportAttributeAccessIssue): conftest.py registers cube_validation
from cube_validation import decisions, latest, pipeline
from cube_validation.config import Comparison, Off

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_validation
from cube_validation.cube_client import sort_school_filters
from cube_validation.reconcile import Group


def _slice() -> pipeline.Sides:
    return pipeline.Sides(
        cube_tables={"m.fct"},
        live={"g.sheet"},
        cells=[pipeline.Cell("c", "{}", "X", 1.0, 2.0, "differs", (("school", "X"),))],
        groups=[
            Group(
                "c",
                (("school", ""),),
                "cube_only",
                3,
                2,
                ("school",),
                cut_rows=(("{}", 3, 0), ('{"Region": "Miami"}', 1, 0)),
            )
        ],
        sql={"c": ("SELECT d", "SELECT c")},
        fingerprints={"c": {"cube": "1", "dashboard": "2"}},
        moved={"m.dim": False},
        cell_sql={"c": {"{}": ["d", "c"]}},
        cell_sql_usd={"c": {"{}": [0.1, 0.2]}},
        students={"c": {("{}", ("X",)): 12}},
    )


def test_a_comparison_slice_survives_json():
    s = _slice()

    back = pipeline.Sides.from_json(json.loads(json.dumps(s.to_json())))

    assert back == s
    assert back.groups[0].cut_rows == (("{}", 3, 0), ('{"Region": "Miami"}', 1, 0))


def test_merging_slices_adds_every_part():
    a = _slice()
    b = pipeline.Sides(
        cube_tables={"m.dim"},
        cells=[pipeline.Cell("d", "{}", "Y", 1.0, 1.0, "pass", ())],
        fingerprints={"d": {"cube": "3", "dashboard": "4"}},
        moved={"m.other": True},
    )

    a.merge(b)

    assert a.cube_tables == {"m.fct", "m.dim"}
    assert [c.comparison for c in a.cells] == ["c", "d"]
    assert set(a.fingerprints) == {"c", "d"}
    assert a.moved == {"m.dim": False, "m.other": True}


def test_an_off_key_leaves_both_fingerprints_as_they_were():
    plain = Comparison(id="c", measure="m", decimals=2)
    off = replace(plain, off=Off("retired", "#6705"))
    fp = {"cube": "1", "dashboard": "2"}
    # What the fingerprints hashed before the comparison had an `off` field.
    before = asdict(plain)
    del before["off"], before["unpublished"]

    assert (
        pipeline.checkpoint_fingerprint(plain, fp)
        == hashlib.sha256(
            json.dumps([before, fp], sort_keys=True, default=str).encode()
        ).hexdigest()
    )
    assert pipeline.checkpoint_fingerprint(off, fp) == pipeline.checkpoint_fingerprint(
        plain, fp
    )
    assert latest.entry_fingerprint(off) == latest.entry_fingerprint(plain)


def test_a_changed_comparison_entry_changes_its_checkpoint_fingerprint():
    a = Comparison(id="c", measure="m", decimals=2)
    fp = {"cube": "1", "dashboard": "2"}

    assert pipeline.checkpoint_fingerprint(a, fp) == pipeline.checkpoint_fingerprint(
        a, dict(fp)
    )
    assert pipeline.checkpoint_fingerprint(a, fp) != pipeline.checkpoint_fingerprint(
        replace(a, decimals=3), fp
    )
    assert pipeline.checkpoint_fingerprint(a, fp) != pipeline.checkpoint_fingerprint(
        a, {**fp, "cube": "9"}
    )


def test_adding_a_reduce_makes_the_comparison_stale():
    from cube_validation import latest
    from cube_validation.config import ColumnPair, RowSpec, ViewConfig

    rows = RowSpec(grain=[ColumnPair("student", "lea")], values=[ColumnPair("v", "vc")])
    plain = Comparison(
        id="c", measure="m", dashboard_view="d.t", rows=rows, confirmed=True
    )
    reduced = replace(
        plain, rows=replace(rows, reduce={"rule": "latest", "by": "calendardate"})
    )
    cfg = ViewConfig(view="v", fact="kipptaf_marts.fct_f", comparisons=[plain])

    assert latest.entry_fingerprint(plain) != latest.entry_fingerprint(reduced)
    assert pipeline.dashboard_rows_sql(cfg, plain) != pipeline.dashboard_rows_sql(
        cfg, reduced
    )


def _sheet_comparisons():
    from cube_validation.config import ColumnPair, RowSpec, ViewConfig

    sheet = Comparison(
        id="c",
        measure="m",
        dashboard_view="d.t",
        sheet_query="AVG(score)",
        dims=[ColumnPair("school", "abbreviation"), ColumnPair("day", "date")],
        filters={"Region": ColumnPair("region", "region_c")},
        defaults={"Region": "Newark"},
        cuts=[{}, {"Region": ["Miami", "Camden"]}],
        dashboard_filters=[
            {"dashboard": "future", "operator": "equals", "values": ["no"]}
        ],
        dashboard_columns={"half": "score / 2"},
    )
    template = Comparison(
        id="t",
        measure="m",
        dashboard_view="d.t",
        sheet_query_sql=(
            "SELECT {dims}, SUM(n) AS value FROM ({rows}) WHERE {where} GROUP BY {dims}"
        ),
        dims=[ColumnPair("school", "abbreviation")],
    )
    rows = Comparison(
        id="r",
        measure="m",
        dashboard_view="d.t",
        sheet_query="AVG(score)",
        dims=[ColumnPair("school", "abbreviation")],
        filters={"Region": ColumnPair("region", "region_c")},
        cuts=[{}, {"Region": "Miami"}],
        dashboard_filters=[
            {"dashboard": "future", "operator": "equals", "values": ["no"]}
        ],
        rows=RowSpec(
            grain=[ColumnPair("student", "lea"), ColumnPair("day", "date")],
            values=[ColumnPair("score", "score_c")],
            dashboard_scope=[
                {"dashboard": "in_scope", "operator": "equals", "values": [True]}
            ],
            reduce={"rule": "latest", "by": "updated"},
        ),
    )
    cfg = ViewConfig(view="v", fact="m.fct", comparisons=[sheet], time_dimension="date")
    return cfg, sheet, template, rows


def test_sheet_query_takes_other_rows_and_keeps_its_fingerprint():
    # The SQL and fingerprints as they stood before `rows` existed: saved
    # rebuild checks and results are keyed on them.
    cfg, sheet, template, _ = _sheet_comparisons()
    rows = "SELECT * FROM (SELECT *, score / 2 AS half FROM `teamster-332318`.`d`.`t`)"
    base = (
        "SELECT school, DATE(day) AS day, AVG(score) AS value "
        f"FROM ({rows}) WHERE CAST(region AS STRING) IN ('Newark') "
        "AND CAST(future AS STRING) IN ('no') GROUP BY 1, 2"
    )
    template_rows = "SELECT * FROM `teamster-332318`.`d`.`t`"
    template_base = (
        f"SELECT school, SUM(n) AS value FROM ({template_rows}) WHERE TRUE "
        "GROUP BY school"
    )

    assert pipeline.sheet_query(cfg, sheet, {}) == base
    assert pipeline.sheet_query(cfg, sheet, {}, rows=None) == base
    assert pipeline.sheet_query(cfg, template, {}) == template_base
    assert pipeline.sheet_query_fingerprint(cfg, sheet) == (
        "a7316550376a45571c304fd561c44546ecc3b187fd923cddce8a0ecd1ad40de9"
    )
    assert pipeline.sheet_query_fingerprint(cfg, template) == (
        "a57343fcbda18df23cfc6bf562572585c253a53f6c4b76fdb23fdc042659ba16"
    )
    assert pipeline.sheet_query(cfg, sheet, {}, rows="SELECT 1") == base.replace(
        rows, "SELECT 1"
    )
    assert pipeline.sheet_query(
        cfg, template, {}, rows="SELECT 1"
    ) == template_base.replace(template_rows, "SELECT 1")


def test_dashboard_rows_keep_their_sql_beside_the_scoped_rows():
    # The reconcile's rows as they stood before `dashboard_scoped_rows_sql`
    # shared their WHERE and ranking.
    cfg, _, _, rows = _sheet_comparisons()

    assert pipeline.dashboard_rows_sql(cfg, rows) == (
        "SELECT * EXCEPT (__reduce_by) FROM (SELECT student, DATE(day) AS day, "
        "score, school, region, COALESCE(CAST(future AS STRING) IN ('no'), FALSE) "
        "AS __df0, updated AS __reduce_by FROM `teamster-332318`.`d`.`t` "
        "WHERE (TRUE) AND (in_scope IN (TRUE))) QUALIFY RANK() OVER "
        "(PARTITION BY student, day, region ORDER BY (__df0 AND TRUE) DESC, "
        "__reduce_by DESC) = 1"
    )
    assert pipeline.dashboard_scoped_rows_sql(cfg, rows) == (
        "SELECT * EXCEPT (__reduce_by) FROM (SELECT *, updated AS __reduce_by "
        "FROM `teamster-332318`.`d`.`t` WHERE (TRUE) AND (in_scope IN (TRUE))) "
        "QUALIFY RANK() OVER (PARTITION BY student, DATE(day), region ORDER BY "
        "(COALESCE(CAST(future AS STRING) IN ('no'), FALSE) AND TRUE) DESC, "
        "__reduce_by DESC) = 1"
    )


def test_cell_sql_drops_cubes_default_limit(monkeypatch):
    class FakeCube:
        def compiled(self, query):
            return pipeline.Compiled("SELECT 1 LIMIT 10000", [], [])

    monkeypatch.setattr(pipeline, "refuse_unless_safe", lambda *a, **k: None)
    cfg = SimpleNamespace(fact="m.fct", also_facts=[])
    ex = pipeline.Expand(cfg, FakeCube(), set(), None)

    assert pipeline._cube_sql(cfg, FakeCube(), {}, set()) == "SELECT 1"
    assert ex.cube_sql({"cell": 1}) == "SELECT 1"
    assert ex.cube_sql({"row": 1}) == "SELECT 1"


def test_cube_fingerprint_unchanged_by_limit_drop(monkeypatch):
    cell = "SELECT c FROM m.fct WHERE s IN ('X') LIMIT 10000"

    class FakeCube:
        def compiled(self, query):
            return pipeline.Compiled(cell, [], [])

    monkeypatch.setattr(pipeline, "refuse_unless_safe", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "sheet_query", lambda *a, **k: "SELECT d")
    monkeypatch.setattr(
        pipeline, "checked_as_of", lambda sql, ts, wh: SimpleNamespace(sql=sql)
    )
    cfg = SimpleNamespace(fact="m.fct", also_facts=[], view="v")
    comparison = Comparison(id="c", measure="m", dims=[], rows=None)
    build = SimpleNamespace(
        start=datetime(2026, 1, 1, tzinfo=UTC), end=datetime(2026, 1, 2, tzinfo=UTC)
    )
    ex = pipeline.Expand(cfg, FakeCube(), set(), None)

    got = pipeline.expanded_fingerprints(cfg, comparison, ex, build)["cube"]

    # The hash of the cell SQL as Cube compiles it, limit kept.
    assert got == decisions.sql_fingerprint(sort_school_filters(cell))
    # What `compare` runs has no limit.
    run = ex.cube_sql(pipeline.cell_query("v", comparison, {}))
    assert "LIMIT" not in run


def test_the_measure_fingerprint_follows_the_measure_s_own_expression(monkeypatch):
    monkeypatch.setattr(pipeline, "refuse_unless_safe", lambda *a, **k: None)
    cfg = SimpleNamespace(fact="d.f", also_facts=[], view="v")
    c = Comparison(id="ada", measure="avg_ada", dims=[], rows=None)

    def fingerprint(sql):
        class FakeCube:
            def compiled(self, query):
                # The comparison's cell query, never a measure-only one, which
                # Cube may answer from a rollup's stored sums.
                assert query == pipeline.cell_query("v", c, {})
                return pipeline.Compiled(sql, [], [])

        return pipeline.measure_fingerprint(
            cfg, c, pipeline.Expand(cfg, FakeCube(), set(), None)
        )

    a = fingerprint(
        "SELECT t.s `v__school`, sum(x) / NULLIF(count(y), 0) `v__avg_ada` FROM d.f t"
    )
    moved = fingerprint(
        "select t.g `v__grade`,   sum(x) / NULLIF(count(y), 0) `v__avg_ada`\nFROM d.g t"
    )
    other = fingerprint(
        "SELECT t.s `v__school`, sum(x) / NULLIF(count(z), 0) `v__avg_ada` FROM d.f t"
    )

    # A view or dim edit under the measure changes Cube's SQL, not the measure.
    assert a == moved and a != other

    # A staged query selects the measure as its last stage's column, so the
    # stages, which hold the formula, are what is fingerprinted.
    staged = "WITH q AS (SELECT sum(x) `m` FROM d.f) SELECT q.`m` `v__avg_ada` FROM q"
    assert fingerprint(staged) != fingerprint(staged.replace("sum(x)", "max(x)"))


def test_a_slice_keeps_its_measure_fingerprint_outside_the_sql_fingerprints():
    sides = _slice()
    cid = next(iter(sides.fingerprints))
    before = dict(sides.fingerprints[cid])
    sides.measures[cid] = "m1"

    saved = sides.to_json()

    assert pipeline.Sides.from_json(saved).measures == {cid: "m1"}
    # What `checkpoint_fingerprint` hashes is unchanged.
    assert saved["fingerprints"][cid] == before
    del saved["measures"]
    assert pipeline.Sides.from_json(saved).measures == {}


def test_measure_and_cube_fingerprints_read_one_compiled_query(monkeypatch):
    monkeypatch.setattr(pipeline, "refuse_unless_safe", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "sheet_query", lambda *a, **k: "SELECT d")
    monkeypatch.setattr(
        pipeline, "checked_as_of", lambda sql, ts, wh: SimpleNamespace(sql=sql)
    )
    seen = []

    class FakeCube:
        def compiled(self, query):
            seen.append(query)
            return pipeline.Compiled(
                "SELECT t.s `v__school`, sum(x) `v__m` FROM d.f t", [], []
            )

    cfg = SimpleNamespace(fact="d.f", also_facts=[], view="v")
    comparison = Comparison(
        id="c", measure="m", dims=[], rows=None, cuts=[{}, {"Region": "Miami"}]
    )
    build = SimpleNamespace(
        start=datetime(2026, 1, 1, tzinfo=UTC), end=datetime(2026, 1, 2, tzinfo=UTC)
    )

    pipeline.expanded_fingerprints(
        cfg, comparison, pipeline.Expand(cfg, FakeCube(), set(), None), build
    )
    pipeline.measure_fingerprint(
        cfg, comparison, pipeline.Expand(cfg, FakeCube(), set(), None)
    )

    expected = pipeline.cell_query("v", comparison, {})
    assert seen == [expected, expected]
