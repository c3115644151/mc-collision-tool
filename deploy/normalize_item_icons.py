#!/usr/bin/env python3
"""Bring every item definition and icon proxy in line with the generator.

The pipeline lives in engine/icons/normalizer.py (importable); this is the command line that runs it.

    python -m mcmodel norm-icons [--apply]
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))


from engine.icons.normalize_run import main


if __name__ == "__main__":
    raise SystemExit(main())
