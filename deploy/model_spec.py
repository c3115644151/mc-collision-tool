#!/usr/bin/env python3
"""What a model set must satisfy, and whose problem every deviation is.

This is the command-line entry: the code lives in engine/model/spec.py.
"""
from __future__ import annotations
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.model.spec import main


if __name__ == "__main__":
    raise SystemExit(main())
