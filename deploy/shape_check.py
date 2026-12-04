#!/usr/bin/env python3
"""Does the collision shape sit where the block's own model is drawn?

This is the command-line entry: the code lives in engine/collision/shape_check.py.
"""
from __future__ import annotations
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.collision.shape_check import main


if __name__ == "__main__":
    raise SystemExit(main())
