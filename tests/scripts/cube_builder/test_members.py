import urllib.parse

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_builder
from cube_builder import members

# trunk-ignore(pyright/reportMissingImports): conftest.py registers cube_match
from cube_match.cube import Compiled, CubeError


class MetaCube:
    """A Cube whose `/meta` lists `cubes` and whose measures compile from `exprs`."""

    def __init__(self, cubes, exprs):
        self._cubes = cubes
        self.exprs = exprs
        self.compiled_queries: list[dict] = []

    def meta(self):
        return {"cubes": self._cubes}

    def compile(self, query, raw_member=None):
        self.compiled_queries.append(query)
        (member,) = query["measures"]
        cube, short = member.split(".", 1)
        fact, expr = self.exprs[member]

        if expr is None:
            raise CubeError(f"cannot compile {member}")

        sql = f"SELECT {expr} `{cube}__{short}`\nFROM kipptaf_marts.{fact} AS `t`"
        return Compiled(sql, [])


def _cube(name, measures, kind=None, **extra):
    entry = {
        "name": name,
        "measures": [{"name": f"{name}.{m}", "title": m.title()} for m in measures],
        "dimensions": [],
        "segments": [],
        **extra,
    }
    if kind:
        entry["type"] = kind
    return entry


def _students():
    cubes = [
        _cube("a", ["count_students"]),
        _cube("b", ["count_students"], kind="cube"),
        _cube("c", ["count_students"]),
        _cube("d", ["count_students"]),
    ]
    exprs = {
        f"{c}.count_students": (f"fct_{c}", f"count(distinct `t`.{c}_id)")
        for c in "abcd"
    }
    return MetaCube(cubes, exprs)


def _dimension(name, title="", **extra):
    return members.Member(
        name=name,
        cube=name.split(".", 1)[0],
        kind="dimension",
        title=title,
        description="",
        sql="",
        sql_fingerprint="",
        fact="",
        **extra,
    )


def test_members_compiles_every_measure_once():
    cube = MetaCube(
        [_cube("a", ["m1", "m2"]), _cube("v", ["m1"], kind="view")],
        {
            "a.m1": ("fct_a", "sum(`t`.x)"),
            "a.m2": ("fct_a", "count(`t`.x)"),
            "v.m1": ("fct_a", "sum(`t`.x)"),
        },
    )

    found = members.members(cube)

    assert sorted(q["measures"][0] for q in cube.compiled_queries) == [
        "a.m1",
        "a.m2",
        "v.m1",
    ]
    by_name = {m.name: m for m in found}
    assert by_name["a.m1"].kind == "measure"
    assert by_name["v.m1"].kind == "measure"
    assert not by_name["a.m1"].view
    assert by_name["v.m1"].view
    assert by_name["a.m1"].cube == "a"
    assert by_name["a.m1"].title == "M1"
    assert by_name["a.m1"].sql == "sum(`t`.x)"
    assert by_name["a.m1"].fact == "fct_a"
    assert by_name["a.m1"].sql_fingerprint


def test_same_sql_groups_equal_expressions_on_one_fact():
    cube = MetaCube(
        [_cube("a", ["m"]), _cube("b", ["n"]), _cube("c", ["o"])],
        {
            "a.m": ("fct_a", "sum(`t`.x)"),
            "b.n": ("fct_a", "SUM(`t`.x)"),
            "c.o": ("fct_a", "sum(`t`.y)"),
        },
    )

    groups = members.same_sql(members.members(cube))

    assert [sorted(m.name for m in g) for g in groups] == [["a.m", "b.n"]]


def test_same_sql_does_not_group_equal_expressions_on_different_facts():
    cube = MetaCube(
        [_cube("a", ["m"]), _cube("b", ["m"])],
        {"a.m": ("fct_a", "sum(`t`.x)"), "b.m": ("fct_b", "sum(`t`.x)")},
    )

    assert members.same_sql(members.members(cube)) == []


def test_members_skips_a_measure_that_fails_to_compile():
    cube = MetaCube(
        [_cube("a", ["good", "bad", "also_good"])],
        {
            "a.good": ("fct_a", "sum(`t`.x)"),
            "a.bad": ("fct_a", None),
            "a.also_good": ("fct_a", "count(`t`.x)"),
        },
    )
    skipped: list[dict] = []

    found = members.members(cube, skipped)

    assert [m.name for m in found] == ["a.good", "a.also_good"]
    assert skipped == [{"name": "a.bad", "reason": "cannot compile a.bad"}]


def test_same_sql_ignores_one_measure_repeated_on_several_views():
    cube = MetaCube(
        [_cube(v, ["m"], kind="view") for v in ("v1", "v2", "v3")],
        {f"{v}.m": ("fct_a", "sum(`t`.x)") for v in ("v1", "v2", "v3")},
    )

    assert members.same_sql(members.members(cube)) == []


def test_same_sql_groups_different_names_on_views_over_one_fact():
    cube = MetaCube(
        [
            _cube("v1", ["count_tardy"], kind="view"),
            _cube("v2", ["tardy_count"], kind="view"),
            _cube("v3", ["count_tardy"], kind="view"),
        ],
        {
            "v1.count_tardy": ("fct_a", "sum(`t`.x)"),
            "v2.tardy_count": ("fct_a", "sum(`t`.x)"),
            "v3.count_tardy": ("fct_a", "sum(`t`.x)"),
        },
    )

    groups = members.same_sql(members.members(cube))

    assert [sorted(m.name for m in g) for g in groups] == [
        ["v1.count_tardy", "v2.tardy_count", "v3.count_tardy"]
    ]


def test_measure_expression_keeps_a_from_inside_a_function():
    sql = (
        "SELECT count(distinct EXTRACT(YEAR FROM `t`.d)) `v__m`, "
        "TRIM(BOTH ' ' FROM 'a from b') x\nFROM kipptaf_marts.fct_a AS `t`"
    )

    assert members._measure_expression(sql, "v", "m") == (
        "count(distinct EXTRACT(YEAR FROM `t`.d)) , TRIM(BOTH ' ' FROM 'a from b') x"
    )


def test_members_lists_dimensions_without_compiling_them():
    dims = [{"name": "a.region", "title": "Region", "description": "Where"}]
    cube = MetaCube(
        [_cube("a", ["m"], dimensions=dims)], {"a.m": ("fct_a", "sum(`t`.x)")}
    )

    found = {m.name: m for m in members.members(cube)}

    assert cube.compiled_queries == [{"measures": ["a.m"]}]
    region = found["a.region"]
    assert (region.kind, region.title, region.description) == (
        "dimension",
        "Region",
        "Where",
    )
    assert (region.sql, region.sql_fingerprint, region.fact) == ("", "", "")


def test_same_sql_ignores_dimensions():
    found = [_dimension("a.region"), _dimension("b.region")]

    assert members.same_sql(found) == []


def test_members_gives_a_view_measure_the_kind_measure():
    cube = MetaCube(
        [_cube("v", ["pct_proficient"], kind="view")],
        {"v.pct_proficient": ("fct_a", "avg(`t`.x)")},
    )

    (found,) = members.members(cube)

    assert found.kind == "measure"


def test_builder_cube_reads_meta_through_cube_match():
    calls = []
    cube = members.BuilderCube(
        "https://cube.example/cubejs-api/v1",
        "s",
        "analyst@example.org",
        fetch=lambda m, u, h, b: calls.append((m, u)) or {"cubes": []},
        sleep=lambda s: None,
    )
    assert cube.meta() == {"cubes": []}
    assert calls == [("GET", "https://cube.example/cubejs-api/v1/meta")]


def test_members_compiles_through_a_real_builder_cube_and_skips_a_nested_sql_error():
    meta = {
        "cubes": [
            {
                "name": "v",
                "type": "view",
                "measures": [{"name": "v.m", "title": "M"}, {"name": "v.bad"}],
                "dimensions": [],
            }
        ]
    }

    def fetch(method, url, headers, body):
        if url.endswith("/meta"):
            return meta
        if "v.bad" in urllib.parse.unquote(url):
            return {"sql": {"error": "cannot compile v.bad"}}
        return {
            "sql": {
                "sql": [
                    "SELECT sum(`t`.x) `v__m` FROM kipptaf_marts.fct_a AS `t` WHERE `t`.y = ?",
                    ["1"],
                ]
            }
        }

    cube = members.BuilderCube(
        "https://cube.example/cubejs-api/v1",
        "s",
        "analyst@example.org",
        fetch=fetch,
        sleep=lambda s: None,
    )
    skipped: list[dict] = []

    found = members.members(cube, skipped)

    assert [(m.name, m.sql, m.fact) for m in found] == [("v.m", "sum(`t`.x)", "fct_a")]
    assert [s["name"] for s in skipped] == ["v.bad"]
