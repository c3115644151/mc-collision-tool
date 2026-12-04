#!/usr/bin/env python3
"""Read the collision shapes the game really has, out of the Java sources.

The reader lives in engine/studio/game_shapes.py; this is the command line that writes
build/index/shapes.json.
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))


from engine.studio.game_shapes import main


if __name__ == "__main__":
    raise SystemExit(main())
