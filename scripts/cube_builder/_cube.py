"""cube-match's Cube client, imported the way each entry point can reach it.

`python -m scripts.cube_builder` reaches it as `scripts.cube_match`; the tests
register cube-match as the top-level `cube_match`.
"""

try:
    from scripts.cube_match.cube import Compiled, Cube, CubeError
except ModuleNotFoundError:
    # trunk-ignore(pyright/reportMissingImports): registered by the tests' conftest.py
    from cube_match.cube import Compiled, Cube, CubeError

__all__ = ["Compiled", "Cube", "CubeError"]
