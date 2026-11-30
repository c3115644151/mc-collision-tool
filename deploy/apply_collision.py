#!/usr/bin/env python3
"""Apply per-cell collision overrides to a solved box artifact, and emit the Java it becomes.

The solver is minutes per model; the edit a person wants ("this box is too tall", "the slats
should not collide") is seconds. Re-solving after every edit is therefore not an option, and
editing the Java by hand loses the next regeneration. This step sits between the two: it reads
the artifact the solver wrote, replaces only the cells the override names, and prints the shape
code that follows.

Override file: artwork/overrides/collision_overrides.json

    {
      "<block_id>": {
        "note": "why this cell is not the machine's answer",
        "cells": {"0,0,0": [[x0, y0, z0, x1, y1, z1], ...]}
      }
    }

A cell listed here is authoritative: its boxes replace the artifact's wholesale. Replacement,
not patching, because a half-applied edit is the kind of state nobody can read back -- with
replacement, the file is the answer, and `--check` can compare it to the artifact.

`--check` is what the gate runs: every override names a cell the artifact actually has, every
box is inside the 0..16 grid with min < max on all three axes, and no cell silently disappears.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS / "collision"))

from generate import to_java  # noqa: E402
from project_paths import collision_overrides  # noqa: E402

# The overrides are the project's own judgement about its content, so they live with the project's
# authoring data (artwork/overrides), not inside the toolkit.
OVERRIDES = collision_overrides()


def load_overrides(path: Path = OVERRIDES) -> dict:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"{path}: expected an object keyed by block id")
    return data


def boxes_are_sane(boxes) -> list[str]:
    problems = []
    for index, box in enumerate(boxes):
        if not isinstance(box, list) or len(box) != 6:
            problems.append(f"box {index}: expected six numbers, got {box!r}")
            continue
        if not all(isinstance(value, (int, float)) for value in box):
            problems.append(f"box {index}: non-numeric value in {box!r}")
            continue
        for axis in range(3):
            low, high = box[axis], box[axis + 3]
            if not (0.0 <= low < high <= 16.0):
                problems.append(f"box {index}: axis {axis} needs 0 <= {low} < {high} <= 16")
    return problems


def resolve(artifact: dict, block_id: str, overrides: dict) -> tuple[dict, list[str]]:
    """cell key -> boxes, after the override for this block id is applied."""
    cells = {key: [list(box) for box in boxes] for key, boxes in artifact.get("cells", {}).items()}
    entry = overrides.get(block_id)
    problems: list[str] = []
    if not entry:
        return cells, problems
    for cell, boxes in (entry.get("cells") or {}).items():
        if cell not in cells:
            problems.append(f"{block_id}: override names cell {cell!r}, "
                            f"but the artifact has {sorted(cells)}")
            continue
        for message in boxes_are_sane(boxes):
            problems.append(f"{block_id} cell {cell}: {message}")
        cells[cell] = [list(box) for box in boxes]
    return cells, problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--block-id", required=True)
    parser.add_argument("--overrides", type=Path, default=OVERRIDES)
    parser.add_argument("--check", action="store_true", help="validate only, print nothing else")
    parser.add_argument("--json-out", type=Path, help="write the resolved cells back out")
    args = parser.parse_args()

    artifact = json.loads(args.artifact.read_text(encoding="utf-8"))
    cells, problems = resolve(artifact, args.block_id, load_overrides(args.overrides))
    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        return 1
    if not cells:
        print(f"{args.artifact}: no cells; was the artifact written by run.py --json?", file=sys.stderr)
        return 1

    if args.check:
        print(f"{args.block_id}: {len(cells)} cell(s) checked against {args.artifact.name}")
        return 0

    if args.json_out:
        payload = {"model": artifact.get("model"), "res": artifact.get("res"),
                   "cells": cells, "overrides": sum(len(c.get("cells") or {})
                                                     for c in [load_overrides(args.overrides).get(args.block_id) or {}])}
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                                 encoding="utf-8", newline="\n")

    for cell in sorted(cells):
        print(f"\n=== cell {cell} ({len(cells[cell])} box) ===")
        print(to_java(cells[cell]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
