#!/usr/bin/env python3
"""One readable index of every block and item a person can tune.

The joining lives in engine/studio/index.py (collect); this is the command line that writes it.

    python -m mcmodel index-blocks [--out build/index/blocks.json]
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))


import argparse
import json
from pathlib import Path

from engine import project as project_paths
from engine.studio.index import collect


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=project_paths.ROOT / "build" / "index" / "blocks.json")
    args = parser.parse_args()
    index = collect()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"index: {args.out}")
    print("  " + ", ".join(f"{k}={v}" for k, v in index["stats"].items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
