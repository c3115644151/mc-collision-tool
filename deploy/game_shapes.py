#!/usr/bin/env python3
"""Read the collision shapes the game really has, out of the Java sources.

The reader lives in engine/studio/game_shapes.py; this is the command line that writes
build/index/shapes.json.
"""
from __future__ import annotations
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.studio.game_shapes import main


if __name__ == "__main__":
    raise SystemExit(main())
