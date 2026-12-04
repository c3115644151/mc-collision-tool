#!/usr/bin/env python3
"""Compare the tuner preview against the game icon, face by face.

The code lives in engine/icons/diag_shading.py; this is the command line.
"""
from __future__ import annotations
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.icons.diag_shading import main


if __name__ == "__main__":
    raise SystemExit(main())
