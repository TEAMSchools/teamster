"""Entry point: `uv run python -m scripts.cube_builder <command>`."""

import sys

from .cli import main

sys.exit(main())
