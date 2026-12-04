"""Reading and merging collision overrides, and the checks a box must pass before it ships."""
from __future__ import annotations

import json
from pathlib import Path

from engine.project import ROOT, collision_overrides
from engine.mesh import variant_states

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
