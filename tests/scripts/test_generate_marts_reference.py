from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

FIXTURE_DIR = Path(__file__).parent / "fixtures"
SCRIPT_PATH = (
    Path(__file__).resolve().parents[2] / "scripts/generate_marts_reference.py"
)


def _load_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "generate_marts_reference", SCRIPT_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["generate_marts_reference"] = module
    spec.loader.exec_module(module)
    return module


gen = _load_module()


def test_parse_fk_edges_reads_model_level_constraints() -> None:
    edges = gen.parse_fk_edges(FIXTURE_DIR / "sample_dim_model_level.yml")

    # model-level foreign_key constraints use `to:` + `columns:`;
    # primary_key constraints (column- and model-level) are ignored.
    assert edges == [
        gen.FkEdge("dim_sample_status", "student_key", "dim_students"),
        gen.FkEdge(
            "dim_sample_status",
            "student_enrollment_key",
            "dim_student_enrollments",
        ),
    ]


def test_parse_fk_edges_reads_foreign_key_constraints() -> None:
    edges = gen.parse_fk_edges(FIXTURE_DIR / "sample_fct_reference.yml")

    # one edge per foreign_key constraint; primary_key ignored; relationships
    # test is NOT double-counted.
    assert edges == [
        gen.FkEdge("fct_sample", "student_enrollment_key", "dim_student_enrollments"),
        gen.FkEdge("fct_sample", "created_date_key", "dim_dates"),
        gen.FkEdge("fct_sample", "solved_date_key", "dim_dates"),
    ]


def test_parse_fk_edges_ignores_relationships_tests_on_table_marts() -> None:
    edges = gen.parse_fk_edges(FIXTURE_DIR / "sample_fct_table_materialized.yml")

    # FK edges come only from literal foreign_key constraints, never from
    # relationships data tests — even on a table-materialized model. The fixture
    # has one literal FK (constrained_key) plus two relationships-only columns
    # (enrollment_key, date_key) and a relationships-only view model; only the
    # literal constraint yields an edge.
    assert edges == [
        gen.FkEdge("fct_table_sample", "constrained_key", "dim_other"),
    ]


def test_parse_fk_edges_reads_config_meta_foreign_key() -> None:
    edges = gen.parse_fk_edges(FIXTURE_DIR / "sample_fct_meta_fk.yml")

    # A table mart records FKs under config.meta.foreign_key instead of as
    # constraints (#4587 / #4821). Both forms yield edges, in column order;
    # primary_key and relationships-only columns still yield nothing.
    assert edges == [
        gen.FkEdge(
            "fct_meta_sample",
            "assessment_administration_key",
            "dim_assessment_administrations",
        ),
        gen.FkEdge("fct_meta_sample", "still_constrained_key", "dim_other"),
    ]


def test_parse_fk_edges_warns_and_skips_legacy_expression(capsys) -> None:
    # An FK constraint using the legacy free-text expression: form (no to:) is
    # skipped, and a warning is emitted so the dropped FK is not silent.
    edges = gen.parse_fk_edges(FIXTURE_DIR / "sample_legacy_expression.yml")

    assert edges == []
    stderr = capsys.readouterr().err
    assert "legacy" in stderr
    assert "dim_legacy_sample" in stderr


def _sample_edges() -> list:
    return [
        gen.FkEdge("fct_x", "enrollment_key", "dim_enrollments"),
        gen.FkEdge("fct_x", "created_date_key", "dim_dates"),
        gen.FkEdge("fct_x", "solved_date_key", "dim_dates"),
        gen.FkEdge("dim_enrollments", "student_key", "dim_students"),
        gen.FkEdge("dim_enrollments", "location_key", "dim_locations"),
        gen.FkEdge("dim_locations", "region_key", "dim_regions"),
    ]


def test_build_adjacency_groups_edges_by_source() -> None:
    adjacency = gen.build_adjacency(_sample_edges())
    assert {e.target for e in adjacency["fct_x"]} == {"dim_enrollments", "dim_dates"}
    assert len(adjacency["fct_x"]) == 3  # two role-qualified date edges kept


def test_snowflake_subgraph_walks_full_chain() -> None:
    adjacency = gen.build_adjacency(_sample_edges())
    sub = gen.snowflake_subgraph(adjacency, "fct_x")

    # every reachable edge is collected (full snowflake chain), including both
    # role-qualified edges to dim_dates and the dim->dim chain to dim_regions.
    assert len(sub) == 6
    assert gen.FkEdge("dim_locations", "region_key", "dim_regions") in sub
    targets = {e.target for e in sub}
    assert {"dim_regions", "dim_students", "dim_dates"} <= targets


def test_snowflake_subgraph_excludes_conformed() -> None:
    adjacency = gen.build_adjacency(_sample_edges())
    sub = gen.snowflake_subgraph(
        adjacency, "fct_x", exclude=frozenset({"dim_dates", "dim_locations"})
    )

    targets = {e.target for e in sub}
    # excluded targets drop out entirely (node + edges)...
    assert "dim_dates" not in targets
    assert "dim_locations" not in targets
    # ...and the chain does not traverse through them: dim_regions was only
    # reachable via the excluded dim_locations, so it disappears too.
    assert "dim_regions" not in targets
    # non-excluded structure is retained.
    assert {"dim_enrollments", "dim_students"} <= targets


def test_collect_fact_names_sorted_from_facts_dir() -> None:
    names = gen.collect_fact_names(gen.MARTS_DIR)
    assert names == sorted(names)
    assert all(n.startswith("fct_") for n in names)
    assert "fct_student_attendance_enrollment_daily" in names
    assert len(names) >= 20


def test_render_erdiagram_emits_labeled_fk_edges() -> None:
    adjacency = gen.build_adjacency(_sample_edges())
    sub = gen.snowflake_subgraph(adjacency, "fct_x")
    block = gen.render_erdiagram(sub, "fct_x")

    assert block.startswith("```mermaid\nerDiagram\n")
    assert block.rstrip().endswith("```")
    assert 'fct_x }o--|| dim_dates : "created_date_key"' in block
    assert 'fct_x }o--|| dim_dates : "solved_date_key"' in block
    assert 'dim_locations }o--|| dim_regions : "region_key"' in block


def test_render_erdiagram_handles_fact_with_no_fks() -> None:
    block = gen.render_erdiagram([], "fct_lonely")
    assert "erDiagram" in block
    assert "fct_lonely {" in block


def test_render_fk_table_lists_direct_fks_sorted() -> None:
    adjacency = gen.build_adjacency(_sample_edges())
    table = gen.render_fk_table(adjacency, "fct_x")

    assert "| FK column | References |" in table
    lines = [ln for ln in table.splitlines() if ln.startswith("| `")]
    # direct FKs only, sorted by column name
    assert lines == [
        "| `created_date_key` | `dim_dates` |",
        "| `enrollment_key` | `dim_enrollments` |",
        "| `solved_date_key` | `dim_dates` |",
    ]


def test_render_page_has_one_h2_per_fact_and_banner() -> None:
    adjacency = gen.build_adjacency(_sample_edges())
    page = gen.render_page(adjacency, ["fct_x"])

    assert page.startswith("# Marts data models\n")
    assert gen.BANNER in page
    assert page.count("\n## ") == 1
    assert "## fct_x" in page


def test_disabled_models_are_skipped(tmp_path: Path) -> None:
    props = tmp_path / "facts" / "properties"
    props.mkdir(parents=True)
    (props / "fct_retired.yml").write_text(
        "models:\n"
        "  - name: fct_retired\n"
        "    config:\n"
        "      enabled: false\n"
        "    columns:\n"
        "      - name: dim_key\n"
        "        config:\n"
        "          meta:\n"
        "            foreign_key:\n"
        "              to: ref('dim_x')\n"
        "              to_columns: [dim_key]\n",
        encoding="utf-8",
    )
    assert gen.collect_fact_names(tmp_path) == []
    assert gen.parse_fk_edges(props / "fct_retired.yml") == []
