#!/usr/bin/env python3
"""Render every item icon proxy as a contact sheet.

The code lives in engine/icons/preview.py; this is the command line.
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))


from engine.icons.preview import main


if __name__ == "__main__":
    raise SystemExit(main())
