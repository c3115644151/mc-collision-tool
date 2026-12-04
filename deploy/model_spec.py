#!/usr/bin/env python3
"""What a model set must satisfy, and whose problem every deviation is.

This is the command-line entry: the code lives in engine/model/spec.py.
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))


from engine.model.spec import main


if __name__ == "__main__":
    raise SystemExit(main())
