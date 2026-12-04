#!/usr/bin/env python3
"""Compare the studio's own renderer against the quads Minecraft baked.

This is the command-line entry: the code lives in engine/mesh/parity.py.
"""
from __future__ import annotations
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.mesh.parity import main


if __name__ == "__main__":
    raise SystemExit(main())
