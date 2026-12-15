"""Options for the Cube dry-run check (test_cube_dry_run.py)."""


def pytest_addoption(parser):
    parser.addoption(
        "--cube-marts-dataset",
        default="kipptaf_marts",
        help="Dry-run against this dataset's copy of each mart it holds,"
        " such as a dbt dev schema; marts it lacks stay on kipptaf_marts.",
    )
