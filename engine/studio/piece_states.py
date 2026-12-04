"""变体状态：一条 override 落在哪个状态上，以及这个状态怎么念、怎么取默认。"""
from __future__ import annotations

import functools
import json
import math
from pathlib import Path

from engine import mesh as block_mesh
from engine import project as project_paths
from engine import variant_labels
from engine.mesh import variant_props, variant_states
from engine.collision.apply import boxes_are_sane, diff_game, game_cells, load_overrides, resolve
from engine.project import ROOT
from engine.studio import paths
from engine.studio.artifacts import artifact_path, load_artifact
from engine.studio.cells import (CELL_AXIS, CELL_PROP_NAMES, STACK_LEVELS, _cell_key, _cells_from_shape_table,
                                 _state_string, _variant_rotation, anchor_triple, cell_offset_of,
                                 declared_anchor, grid_offset, model_bbox, model_span, property_ranges)
from engine.studio.index import normalise_state, shipped_shapes


DIRECTIONS = {"north": "朝北", "east": "朝东", "south": "朝南", "west": "朝西",
              "up": "朝上", "down": "朝下"}
def state_entry(entry: dict, state: str | None) -> dict:
    """The override entry that applies to one variant: its own, else the block-wide one.

    A tea pot with cups needs different boxes than the empty pot, so an override has to name the
    state it was tuned in. Blocks without variants keep the flat {"cells": ...} shape.
    """
    if not isinstance(entry, dict):
        return {}
    variants = entry.get("variants") or {}
    if state and state in variants and isinstance(variants[state], dict):
        return variants[state]
    return entry
def apply_state(block: str, cells: dict, state: str | None) -> tuple[dict, dict]:
    entry = state_entry(load_overrides(paths.OVERRIDES).get(block) or {}, state)
    merged = {key: [list(box) for box in boxes] for key, boxes in cells.items()}
    for cell, boxes in (entry.get("cells") or {}).items():
        merged[cell] = [list(box) for box in boxes]
    return merged, entry
def default_state(name: str) -> str | None:
    """The state the studio shows before anyone picks a variant.

    Two views were picking differently: the row list fell back to its first group (朝东),
    while the mesh fell back to the blockstate's own first entry (朝北). Same block, same
    second, two orientations - so the piece looked "wrong until you switch a variant and come
    back". Both now ask this one function.
    """
    known = variant_states(name)
    if known and known[0] != "默认":
        return known[0]
    # multipart 件的变体键不是状态，是条件（{"facing": "north"}）。默认状态取第一条条件：
    # 它就是方块刚放下时的朝向，网格和列表从这里出发才一致。
    data = block_mesh.blockstate(name)
    for props, _value in data.get("multipart") or []:
        if props:
            return _state_string(props)
    return known[0] if known else None
def resolve_state(name: str, state: str | None) -> str | None:
    """A partial state ("composition=silver") names a look, not a full state.

    The item that places a block usually pins one or two properties and lets the rest default.
    The studio has to expand that to a real state before asking for a shape or a mesh, otherwise
    every placement button looks like it does nothing.
    """
    if not state:
        return state
    known = variant_states(name)
    if state in known or not known:
        return state
    wanted = {}
    for part in state.split(","):
        name_, _, value = part.partition("=")
        if name_:
            wanted[name_] = value
    if not wanted:
        return state
    for candidate in known:
        props = variant_props(candidate)
        if all(props.get(key) == value for key, value in wanted.items()):
            return candidate
    return state
def _quirks(name: str) -> dict:
    """The special cases this model needs, or nothing. Never fatal: a report, not a verdict."""
    try:
        return block_mesh.model_quirks(name)
    except Exception as error:
        return {"error": str(error)}
def variant_label(states: list[str], keep_numbers: bool = False) -> str:
    """Name a group by the properties that describe its look, not by pile size or rotation.

    count/level say how many of the same thing are stacked; facing says which way it points.
    """
    values: dict[str, set] = {}
    for state in states:
        if "=" not in state:
            continue    # multipart 的伪状态“默认”不是属性
        for part in state.split(","):
            name, _, value = part.partition("=")
            if name and name != "facing":
                values.setdefault(name, set()).add(value)
    parts = []
    for name in sorted(values):
        items = sorted(values[name])
        if all(item.isdigit() for item in items) and not keep_numbers:
            continue
        parts.append(name + "=" + "/".join(items))
    return ",".join(parts) or "默认"
