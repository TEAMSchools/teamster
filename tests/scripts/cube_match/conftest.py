"""Load `scripts/cube_match` as the top-level package `cube_match`.

`tests/scripts/__init__.py` makes `scripts` resolve to the test package, so
the package is registered under its own name before any test imports it.
"""

import importlib.util
import sys
from pathlib import Path

_PKG = Path(__file__).resolve().parents[3] / "scripts" / "cube_match"

if "cube_match" not in sys.modules:
    _spec = importlib.util.spec_from_file_location(
        "cube_match", _PKG / "__init__.py", submodule_search_locations=[str(_PKG)]
    )
    assert _spec is not None and _spec.loader is not None
    _module = importlib.util.module_from_spec(_spec)
    sys.modules["cube_match"] = _module
    _spec.loader.exec_module(_module)
