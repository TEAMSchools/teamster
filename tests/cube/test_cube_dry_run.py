"""Dry-run every Cube multi-stage measure in BigQuery. Local only: no workflow
runs this file, because it needs the developer's own Google Cloud login.

Run before pushing a Cube model change, and with --cube-marts-dataset after a
dev build of a dbt change that a Cube mart depends on.
"""

import json
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CUBE_DIR = REPO_ROOT / "src" / "cube"


def compile_sql(query: dict, security_context: dict) -> str:
    """BigQuery SQL Cube's /sql would produce for query, params inlined."""
    assert (CUBE_DIR / "node_modules" / "@cubejs-backend").is_dir(), (
        "Cube packages missing: run `npm ci --prefix src/cube`"
    )
    proc = subprocess.run(
        ["node", "compile-sql.js", "model"],
        cwd=CUBE_DIR,
        input=json.dumps({"query": query, "securityContext": security_context}),
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.returncode == 0, proc.stderr.strip()
    # Cube prints a Cube Store warning on stdout first; the JSON is the last line.
    return json.loads(proc.stdout.strip().splitlines()[-1])["sql"]


def test_compile_sql_reaches_rows():
    ctx = {"groups": ["student"], "allowed_student_abbreviations": ["TEAM", "Rise"]}
    sql = compile_sql(
        {
            "measures": [
                "student_assessment_scores_view.pct_students_at_level",
                "student_assessment_scores_view.count_students",
            ],
            "dimensions": ["student_assessment_scores_view.mastery_level"],
        },
        ctx,
    )
    assert "1 = 0" not in sql
    assert "kipptaf_marts.dim_student_enrollments" in sql
    assert "'TEAM'" in sql and "cte_4" in sql  # params inlined; 5 CTEs
