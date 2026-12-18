"""Entry point: `uv run python -m scripts.cube_match <command>`."""

import sys

from .cli import main

sys.exit(main())
