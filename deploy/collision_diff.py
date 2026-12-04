#!/usr/bin/env python3
"""Every tuned cell that the game does not collide with yet, in one table.

This is the command-line entry: the code lives in engine/collision/diff.py.
"""
from __future__ import annotations
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.collision.diff import main


if __name__ == "__main__":
    raise SystemExit(main())
