#!/usr/bin/env python3
"""Catch the three render-semantics mistakes that cost this project the most time.

This is the command-line entry: the code lives in engine/model/render_semantics.py.
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))


from engine.model.render_semantics import main


if __name__ == "__main__":
    raise SystemExit(main())
