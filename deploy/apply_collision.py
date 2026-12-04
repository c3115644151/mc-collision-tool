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

import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))


import argparse
import json
import sys
from pathlib import Path

from engine.project import ROOT  # noqa: E402  (imported with the rest below, before first use)

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / "collision"))

from engine.collision.generate import to_java  # noqa: E402
from engine.project import collision_overrides  # noqa: E402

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


def state_entry(entry: dict, state: str | None) -> dict:
    """The override entry for one variant, else the block-wide one.

    An override may carry "variants": {"facing=north,cup_count=1": {"cells": ...}}; a variant is a
    different look with its own boxes, so resolving one state must not leak into another.
    """
    if not isinstance(entry, dict):
        return {}
    variants = entry.get("variants") or {}
    if state and state in variants and isinstance(variants[state], dict):
        return variants[state]
    return entry


def resolve(artifact: dict, block_id: str, overrides: dict,
            state: str | None = None) -> tuple[dict, list[str]]:
    """cell key -> boxes, after the override for this block id (and state) is applied."""
    cells = {key: [list(box) for box in boxes] for key, boxes in artifact.get("cells", {}).items()}
    entry = state_entry(overrides.get(block_id) or {}, state)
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


def game_cells(block_id: str, state: str | None = None,
               shapes_index: Path | None = None) -> dict[str, list]:
    """The cells the game itself collides with, keyed the way the solver keys them.

    A tuning written into the override file but not into the block class never reaches the game;
    comparing the two answers per cell is the only way to see that. Layer blocks keep one shape per
    block, so the layer index is the cell row (the same convention the studio uses).
    """
    path = shapes_index or (ROOT / "build/index/shapes.json")
    if not path.is_file():
        return {}
    try:
        entry = (json.loads(path.read_text(encoding="utf-8")).get("blocks") or {}).get(block_id) or {}
    except (OSError, ValueError):
        return {}
    layers = entry.get("layers") or []
    if layers:
        return {f"0,{index},0": [list(box) for box in layer] for index, layer in enumerate(layers) if layer}
    variants = entry.get("variants") or {}
    key = state
    if key is None and variants:
        key = next(iter(variants))
    boxes = variants.get(key) if key else None
    if boxes is None:
        boxes = entry.get("boxes")
    if not boxes:
        return {}
    return {"0,0,0": [list(box) for box in boxes]}


def _box_key(boxes) -> tuple:
    return tuple(sorted(tuple(round(value, 4) for value in box) for box in boxes))


def diff_game(cells: dict, game: dict, state: str | None = None) -> list[str]:
    """One line per cell where the tuned boxes and the game's boxes disagree.

    An empty game reading is "unknown", not "different": a dynamic shape the dump could not read
    must not be reported as a tuning that failed to land.
    """
    if not game:
        return []
    problems = []
    for cell in sorted(set(cells) | set(game)):
        tuned = cells.get(cell) or []
        shipped = game.get(cell) or []
        if _box_key(tuned) == _box_key(shipped):
            continue
        problems.append(f"{state or 'default'} cell {cell}: tuned {len(tuned)} box, game "
                        f"{len(shipped)} box — the game collides with a different shape")
    return problems


def variant_states(overrides: dict, block_id: str) -> list[str]:
    """States this block has tuned boxes for, in file order."""
    entry = overrides.get(block_id) or {}
    return list((entry.get("variants") or {}).keys())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--block-id", required=True)
    parser.add_argument("--overrides", type=Path, default=OVERRIDES)
    parser.add_argument("--check", action="store_true", help="validate only, print nothing else")
    parser.add_argument("--json-out", type=Path, help="write the resolved cells back out")
    parser.add_argument("--state", action="append", default=None,
                        help="resolve this state's overrides; repeatable. Default: every tuned state.")
    parser.add_argument("--blockstate", type=Path,
                        help="the blockstate json, used to name the states a block really has")
    parser.add_argument("--diff-game", action="store_true",
                        help="say which tuned states are not what the game collides with yet")
    parser.add_argument("--shapes-index", type=Path, default=None,
                        help="game_shapes.py index used by --diff-game (default build/index/shapes.json)")
    args = parser.parse_args()

    artifact = json.loads(args.artifact.read_text(encoding="utf-8"))
    overrides = load_overrides(args.overrides)
    states = args.state or (variant_states(overrides, args.block_id) or [None])

    if args.diff_game:
        lines = []
        for state in states:
            cells, problems = resolve(artifact, args.block_id, overrides, state)
            if problems:
                for problem in problems:
                    print(problem, file=sys.stderr)
                return 1
            game = game_cells(args.block_id, state, args.shapes_index)
            if not game:
                lines.append(f"{state or 'default'}: the game has no shape recorded for this state")
                continue
            lines.extend(diff_game(cells, game, state))
        if not lines:
            print(f"{args.block_id}: every tuned state matches the game")
            return 0
        for line in lines:
            print(line)
        return 0
    if args.check:
        total = 0
        for state in states:
            cells, problems = resolve(artifact, args.block_id, overrides, state)
            for problem in problems:
                print(problem, file=sys.stderr)
            if problems:
                return 1
            total += len(cells)
        label = f"{len(states)} state(s), " if states != [None] else ""
        print(f"{args.block_id}: {label}{total} cell(s) checked against {args.artifact.name}")
        return 0

    resolved = {}
    for state in states:
        cells, problems = resolve(artifact, args.block_id, overrides, state)
        if problems:
            for problem in problems:
                print(problem, file=sys.stderr)
            return 1
        if not cells:
            print(f"{args.artifact}: no cells; was the artifact written by run.py --json?",
                  file=sys.stderr)
            return 1
        resolved[state] = cells

    if args.json_out:
        payload = {"model": artifact.get("model"), "res": artifact.get("res"),
                   "cells": {state: cells for state, cells in resolved.items()} if len(resolved) > 1
                            else resolved[states[0]],
                   "states": [s for s in resolved if s]} if len(resolved) > 1 else {"model": artifact.get("model"),
                   "res": artifact.get("res"), "cells": resolved[states[0]]}
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                                 encoding="utf-8", newline="\n")

    for state, cells in resolved.items():
        if state:
            print(f"\n=== state {state} ===")
        for cell in sorted(cells):
            print(f"\n--- cell {cell} ({len(cells[cell])} box) ---")
            print(to_java(cells[cell]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())