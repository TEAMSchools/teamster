"""Every dbt column of a mart a cube reads carries ``config.meta.contains_pii``."""

import importlib.util
import sys
from pathlib import Path

import pytest

_SCRIPT = Path("scripts/sync_cube_descriptions.py")
_MODULE_NAME = "sync_cube_descriptions"


def _load_script():
    spec = importlib.util.spec_from_file_location(_MODULE_NAME, _SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[_MODULE_NAME] = mod
    spec.loader.exec_module(mod)
    return mod


_MOD = _load_script()
_MARTS = _MOD._cube_read_marts()


@pytest.mark.parametrize("mart", _MARTS, ids=_MARTS)
def test_cube_read_mart_columns_are_tagged(mart: str) -> None:
    tags = _MOD._load_dbt_pii_tags(mart)
    assert tags is not None, f"no dbt properties YAML defines {mart}"
    untagged = sorted(col for col, tag in tags.items() if not isinstance(tag, bool))
    assert not untagged, f"{mart} columns missing config.meta.contains_pii: {untagged}"
