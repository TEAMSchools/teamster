"""Options for the Cube dry-run check (test_cube_dry_run.py)."""


def pytest_addoption(parser):
    parser.addoption(
        "--cube-marts-dataset",
        default="kipptaf_marts",
        help="Dataset holding your rebuilt marts, such as a dbt dev schema.",
    )
    parser.addoption(
        "--cube-marts-tables",
        default="",
        help="Comma-separated marts to read from --cube-marts-dataset;"
        " every other mart stays on kipptaf_marts.",
    )
