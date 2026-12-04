#!/usr/bin/env python3
"""Catch the three render-semantics mistakes that cost this project the most time.

This is the command-line entry: the code lives in engine/model/render_semantics.py.
"""
from __future__ import annotations
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.model.render_semantics import main


if __name__ == "__main__":
    raise SystemExit(main())
