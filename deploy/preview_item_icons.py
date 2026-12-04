#!/usr/bin/env python3
"""Render every item icon proxy as a contact sheet.

The code lives in engine/icons/preview.py; this is the command line.
"""
from __future__ import annotations
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.icons.preview import main


if __name__ == "__main__":
    raise SystemExit(main())
