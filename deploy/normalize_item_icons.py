#!/usr/bin/env python3
"""Bring every item definition and icon proxy in line with the generator.

The pipeline lives in engine/icons/normalizer.py (importable); this is the command line that runs it.

    python -m mcmodel norm-icons [--apply]
"""
from __future__ import annotations
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.icons.normalize_run import main


if __name__ == "__main__":
    raise SystemExit(main())
