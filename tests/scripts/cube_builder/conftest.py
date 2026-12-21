"""Load `scripts/cube_builder` and `scripts/cube_match` as top-level packages.

`tests/scripts/__init__.py` makes `scripts` resolve to the test package, so each
package is registered under its own name before any test imports it.
"""

import importlib.util
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"

for _name in ("cube_match", "cube_builder"):
    if _name not in sys.modules:
        _spec = importlib.util.spec_from_file_location(
            _name,
            _SCRIPTS / _name / "__init__.py",
            submodule_search_locations=[str(_SCRIPTS / _name)],
        )
        assert _spec is not None and _spec.loader is not None
        _module = importlib.util.module_from_spec(_spec)
        sys.modules[_name] = _module
        _spec.loader.exec_module(_module)
