#!/usr/bin/env python3
"""Solve collision boxes for every authored model and write the artifacts.

The tuner and the collision-apply step both read one artifact per block from build/collision/.
Before this script that set only existed if somebody remembered the loop; the solver is now
seconds per model, so the loop is cheap enough to be the default step:

    python deploy/solve_all_collisions.py          # fast mode, every source
    python deploy/solve_all_collisions.py --mode exact

Order is by source path so two runs produce the same files in the same order. A model that fails
to solve is reported and the run exits non-zero: a missing artifact looks exactly like "not tuned
yet" to the tuner, which is the wrong story to tell.
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))


import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parent
# Sources live with the project's authoring data (artwork/model_sources), not next to this script:
# the hardcoded sibling directory went empty when the pipeline moved, and the batch then reported
# "no sources to solve" while the tuner showed a full list from its own (stale) artifacts.
from engine.project import ROOT as PROJECT_ROOT, model_sources  # noqa: E402

SOURCES = model_sources()
OUT = PROJECT_ROOT / "build" / "collision"
COLLISION = TOOLS / "collision"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--res", type=int, default=16)
    parser.add_argument("--mode", choices=("fast", "exact"), default="fast",
                        help="fast = compress_adaptive (seconds); exact = zero-air solve")
    parser.add_argument("--only", default="", help="comma separated source stems")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    wanted = {name.strip() for name in args.only.split(",") if name.strip()}
    sources = sorted(SOURCES.rglob("*.bbmodel"))
    if wanted:
        sources = [path for path in sources if path.stem in wanted]
    if not sources:
        print("no sources to solve", file=sys.stderr)
        return 1

    args.out.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    failures = []
    rows = []
    for source in sources:
        target = args.out / (source.stem + ".json")
        command = [sys.executable, "run.py", str(source), "--res", str(args.res),
                   "--json", str(target), "--no-validate"]
        if args.mode == "fast":
            command.append("--allow-exposure")
        clock = time.perf_counter()
        result = subprocess.run(command, cwd=str(COLLISION), capture_output=True, text=True,
                                encoding="utf-8", errors="replace")
        elapsed = time.perf_counter() - clock
        cells = boxes = 0
        if target.is_file():
            payload = json.loads(target.read_text(encoding="utf-8"))
            cells = len(payload.get("cells", {}))
            boxes = sum(len(value) for value in payload.get("cells", {}).values())
        detail = "%5.1fs  %2d cell  %3d box  %s" % (elapsed, cells, boxes, source.stem)
        print(("    " if result.returncode == 0 else "FAIL") + detail, flush=True)
        rows.append({"source": str(source.relative_to(SOURCES)), "seconds": round(elapsed, 1),
                     "cells": cells, "boxes": boxes, "exit": result.returncode})
        if result.returncode != 0:
            failures.append((source, result.stdout + result.stderr))

    total = time.perf_counter() - started
    print("\n%d model(s), %d boxes, %.1fs total (%s)"
          % (len(sources), sum(row["boxes"] for row in rows), total, args.mode))
    for source, log in failures:
        print("\n=== %s ===\n%s" % (source, log[-2000:]), file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
