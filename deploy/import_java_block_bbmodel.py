#!/usr/bin/env python3
"""Import a Java-block .bbmodel's native cube geometry/UVs and embedded texture.

This is the command-line entry: the code lives in engine/model/importer.py.
"""
from __future__ import annotations
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.model.importer import main


if __name__ == "__main__":
    raise SystemExit(main())
