"""Pieces and their labels: which cells a state draws, what each row is called, and where overrides hit."""
from __future__ import annotations

import json
import functools
import math
from pathlib import Path

from engine import mesh as block_mesh
from engine import variant_labels
from engine import project as project_paths
from engine.project import ROOT
from engine.mesh import variant_props, variant_states
from engine.collision.apply import load_overrides, resolve, boxes_are_sane
from engine.studio import paths
from engine.studio.artifacts import artifact_path, load_artifact
from engine.studio.cells import (CELL_AXIS, CELL_PROP_NAMES, STACK_LEVELS, _cell_key, _cells_from_shape_table, _state_string, _variant_rotation, anchor_triple, cell_offset_of, declared_anchor, grid_offset, model_bbox, model_span, property_ranges)
from engine.studio.index import normalise_state, shipped_shapes
from engine.collision.apply import diff_game, game_cells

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
def _labelled_variants(name: str, placements: list) -> list[dict]:
    """Attach which item puts this look down: several items can share one block and differ by state."""
    rows = shape_variants_for(name)
    if not placements:
        return rows
    return [dict(row, item=_placement_item(placements, row.get("state") or "")) for row in rows]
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
def label_groups(name: str, groups: list[dict]) -> list[dict]:
    """Name the geometry groups: the project's own wording first, a generic name=value otherwise."""
    spec = block_spec(name)

    def readable(group: dict) -> str | None:
        # block_mesh 已经按「方块规则 → 通用措辞」命名过了，这里只补它没给出的（multipart 的伪状态等）。
        return (variant_labels.label_for(group.get("states") or [group.get("state", "")], spec)
                or group.get("label"))

    # 行现在按朝向分开：作者给的措辞通常不念方向，同一个名字在四个朝向各出现一次，不补前缀
    # 就没法分辨哪一行是朝东的那一行。前缀取自状态属性，不写死任何措辞。
    facing_of = {}
    for group in groups:
        props = variant_props(group.get("state") or "")
        facing_of[id(group)] = props.get("facing")
    facings = {value for value in facing_of.values() if value}
    readable_labels = []
    for group in groups:
        label = readable(group)
        facing = facing_of.get(id(group))
        if label and len(facings) > 1 and facing and DIRECTIONS.get(facing):
            if not label.startswith(DIRECTIONS[facing]):
                label = DIRECTIONS[facing] + " · " + label
        readable_labels.append(label)
    base = [label or variant_label(group.get("states") or [group.get("state", "")])
            for group, label in zip(groups, readable_labels)]
    counts = {label: base.count(label) for label in set(base)}
    for group, label, own in zip(groups, base, readable_labels):
        # 工程给了读得懂的名字就照用；通用属性名重名时退回带数字的原始写法。
        group["label"] = label if own or counts[label] <= 1 else \
            variant_label(group.get("states") or [], keep_numbers=True)
        group["count"] = len(group.get("states") or [group.get("state", "")])
    # 读得懂的名字重名，说明两组几何在人眼里是同一件东西（同一摞书换个靠墙偏移）。
    # 这时不是给第二行加序号，而是并成一行：states 合起来，切换仍能落到每一个具体状态。
    merge = variant_labels.merge_same_label(spec)
    order: list[dict] = []
    by_label: dict[str, dict] = {}
    for group in groups:
        if merge and group["label"] in by_label:
            first = by_label[group["label"]]
            union = list(dict.fromkeys((first.get("states") or []) + (group.get("states") or [])))
            first["states"] = union
            first["count"] = len(union)
            continue
        by_label[group["label"]] = group
        order.append(group)
    seen: dict[str, int] = {}
    for group in order:
        label = group["label"]
        seen[label] = seen.get(label, 0) + 1
        if seen[label] > 1:
            group["label"] = f"{label} · {seen[label]}"
    return order
def _lanes_label(value: str) -> str:
    """lanes 是三条车道的位掩码（分件沿本体横向只铺被选中的那几条），不是宽度数。"""
    try:
        bits = int(value)
    except ValueError:
        return f"lanes={value}"
    picked = [str(i + 1) for i in range(3) if bits & (1 << i)]
    if not picked:
        return "无线条"
    return "车道 " + "+".join(picked)
def _shape_table_variants(name: str) -> list[dict]:
    """Blocks whose model is drawn by a block-entity renderer still have per-state shapes.

实体渲染件的 blockstate 只有一个占位模型，真正的分件由该件的方块实体渲染器画，
    但 Java 的形状表按 facing × lanes 给盒子（1280 条）。这种方块的行只能从形状表来：
    每个"朝向 × 宽度"一行的盒子都不同，而 blockstate 那条路只看得见一行"默认"。
    """
    entry = shipped_shapes().get(name) or {}
    variants = entry.get("variants") or {}
    if len(variants) <= 1:
        return []
    cell_props = {"layer", "column", "row", "px", "py", "half", "part"}
    groups: dict[tuple, dict] = {}
    for state, boxes in variants.items():
        props = variant_props(state)
        if not boxes or any(prop in props for prop in cell_props):
            continue
        keys = tuple((k, props[k]) for k in ("facing", "lanes") if k in props)
        if not keys:
            keys = (("facing", ""),)
        entry_row = groups.setdefault(keys, {"state": state, "states": [],
                                             "changed": props, "look_groups": {}})
        entry_row["states"].append(state)
    rows = []
    for keys, row in groups.items():
        props = dict(keys)
        parts = []
        facing = props.get("facing")
        if facing:
            parts.append(DIRECTIONS.get(facing, facing))
        if "lanes" in props:
            parts.append(_lanes_label(props["lanes"]))
        row["label"] = " · ".join(parts) or "默认"
        row["count"] = len(row["states"])
        rows.append(row)
    order = {name: i for i, name in enumerate(("north", "east", "south", "west"))}
    rows.sort(key=lambda r: (order.get(variant_props(r["state"]).get("facing", ""), 9),
                             int(variant_props(r["state"]).get("lanes", "0") or 0)))
    return rows
def shape_variants_for(name: str) -> list[dict]:
    """The variants the studio offers: one entry per geometry group.

    Shape groups already collapse facing and cell selectors, and keep anything that changes the
    silhouette. What must NOT happen is collapsing groups that differ only by a numeric property:
    a camp book's count=3 is a different model from count=2, and merging them made every stack show
    the two-book model.
    """
    groups = block_mesh.shape_variants(name)
    if len(groups) <= 1:
        shaped = _shape_table_variants(name)
        if shaped:
            return label_groups(name, shaped)
        return label_groups(name, groups or [{"state": "默认", "label": "默认", "states": ["默认"]}])
    # 不再把“只差一个数字”的组并起来：数量变体的 count 换的是另一份模型（1/2/3/4 本各是一个样子），
    # 合并之后每组都只能画到第一个状态的模型，选“3 本”看到的却是 2 本。
    return label_groups(name, groups)
def block_spec(name: str) -> dict | None:
    """The project's own names for this block's variants, or None to use the generic wording."""
    return variant_labels.spec_for(ROOT, name)
def blockstate_stamp(name: str) -> float:
    path = project_paths.assets_root() / "blockstates" / f"{name.split(':')[-1]}.json"
    return path.stat().st_mtime if path.is_file() else 0.0
def _non_numeric_props(state: str) -> tuple:
    """The props of a state with the numeric ones dropped: pose, shape, ... but not count/level."""
    pairs = []
    for part in state.split(","):
        key, _, value = part.partition("=")
        if key == "facing":
            continue
        if value.isdigit():
            continue
        pairs.append((key, value))
    return tuple(sorted(pairs))
def shipped_cells(name: str, state: str | None = None) -> dict[str, list] | None:
    """The hitbox the game itself uses, straight out of the Java sources (game_shapes.py).

    Layers become cells on the vertical axis: LAYER 0 is the bottom cell of a multiblock piece, so
    "0,<i>,0" is the same key the solver writes for that cell. That is the game's own convention
    not a guess: matching a layer's boxes against the model parts was tried and is ambiguous --
    per-layer shapes of one piece can overlap the same columns, and storeys can overlap in z.
    """
    shape = shipped_shapes().get(name)
    if not shape:
        return None
    variants = shape.get("variants") or {}
    key = normalise_state(state) if state else ""
    variant = variants.get(key) if key else None
    if variant is None and key:
        # A blockstate may leave a property out (its default is implied); the dump always writes
        # every property. Match on the properties the studio actually names.
        wanted = dict(part.split("=", 1) for part in key.split(",") if "=" in part)
        # 形状表可能只按朝向列（挂件只剩 facing），而状态里带 layer/column/row：先按全部属性找，
        # 找不到再丢掉格子属性找一次——否则同一格会被报成"游戏里 0 盒"。
        for selection in (wanted, {k: v for k, v in wanted.items() if k not in CELL_PROP_NAMES}):
            if not selection:
                continue
            for candidate, boxes in variants.items():
                props = dict(part.split("=", 1) for part in candidate.split(",") if "=" in part)
                if all(props.get(name) == value for name, value in selection.items()):
                    variant = boxes
                    break
            if variant is not None:
                break
    if variant is not None:
        # A shape the game itself has for this state (empty means this state collides with nothing,
        # which is a real answer for an open gate).
        return {"0,0,0": [list(box) for box in variant]}
    layers = shape.get("layers") or []
    if layers:
        cells = {f"0,{index},0": [list(b) for b in layer] for index, layer in enumerate(layers) if layer}
        return cells or None
    boxes = shape.get("boxes") or []
    if not boxes or shape.get("unresolved"):
        return None
    return {"0,0,0": [list(b) for b in boxes]}
@functools.lru_cache(maxsize=None)
def piece_cells(name: str, state: str | None) -> tuple[dict[str, list], dict[str, str]]:
    """Every block position this piece covers, with the shape the game gives that position.

    A multi-cell piece is not one shape: the ladder's lower half is one block and its upper half is
    another, some pieces have three storeys, others keep each column as its own state. Each cell is owned
    by the state that names it, so the studio can edit them one by one and save each under its own
    state instead of pretending there is a single box.

    Returns (cells, owners); boxes are in the cell's own 0..16 frame.
    """
    data = block_mesh.blockstate(name)
    candidates: list[str] = []
    for props, _value in data["variants"]:
        candidates.append(_state_string(props))
    for props, _apply in data["multipart"]:
        picked = {key: (value if isinstance(value, str) else (value[0] if value else ""))
                  for key, value in props.items()}
        candidates.append(_state_string(picked))
    cells: dict[str, list] = {}
    owners: dict[str, str] = {}
    # 整件模型只占一格时，格子并集是错的：床的 216 个形状是多格系统里"某一格"的样子，模型
    # 只有一格大，把九个格子都摆出来就是盒子散在模型外面。只有模型本身跨格（多格件 x -16..32）
    # 才并集。判据取模型包围盒，不猜属性。
    span = model_span(name)
    if span and max(span) <= 16.0 + 1e-6:
        live = shipped_cells(name, state) or {}
        single = {key: [list(box) for box in boxes] for key, boxes in live.items() if boxes}
        if single:
            return single, {key: (state or "") for key in single}
    table = _cells_from_shape_table(name, state)
    if table:
        return table, {key: (state or "") for key in table}
    current = variant_props(state) if state else {}
    cell_props = {"layer", "column", "row", "half", "part", "px", "py"}
    # 一件家具只有一个"朝向"：候选里混着 north/east 的状态会把同一件东西摆两遍。
    # 以当前状态（没有就取第一候选）的非格属性为准，其他的直接跳过。
    # 朝向决定格偏移（ArchBlock.rotateOffset），所以一格件的朝向要从"正在看的那个状态"取；
    # 页面给的可能是部分状态（facing=north）或伪状态（默认），那就按 north 起步。
    if "facing" not in current:
        current = {"facing": "north"}
    anchor = current

    def affinity(candidate: str) -> int:
        """How well a candidate matches the state on show, ignoring the cell properties."""
        props = variant_props(candidate)
        return sum(1 for key, value in current.items()
                   if key not in cell_props and props.get(key) == value)

    # 同样亲和的候选里，属性更多的先占格：多格方块常带一个"默认"变体（没有 px/py），
    # 它排前面会把中心格抢走，于是那两格的盒子被丢掉。
    for candidate in sorted(set(candidates), key=lambda c: (-affinity(c), -len(variant_props(c)), c)):
        props = variant_props(candidate)
        if any(props.get(key) != value for key, value in anchor.items() if key not in cell_props):
            continue
        named = None
        if any(prop in props for prop in CELL_AXIS):
            span_bbox = model_bbox(name)
            rot = _variant_rotation(name, state)
            # 不在这里预旋转：格子键留在"属性空间"，cell_offsets 再按变体转一次。
            # 两边都转就是转两次——朝北看不出来（单位矩阵），朝东/西时盒子只会平移不跟模型转。
            named = (None, grid_offset(props, property_ranges(name), span_bbox, None, anchor_triple(name)))
        key = f"{named[1][1] // 16},{named[1][0] // 16},{named[1][2] // 16}" if named else _cell_key(props)
        if key in owners:
            continue
        boxes_cells = shipped_cells(name, candidate)
        boxes = [list(box) for group in (boxes_cells or {}).values() for box in group]
        if not boxes:
            continue
        offset = named[1] if named else cell_offset_of(key)
        # 逐状态的形状有时是本格坐标（多格件：每格都是 0..16 里的小盒子），有时是整件坐标（按格属性点名的件
        # layer=1 直接给 y 16..32）。判据只看数据本身：越出 0..16 就是整件坐标，减掉格偏移；
        # 全在本格内就是本格坐标，原样保留。混着按一边处理，另一边的盒子会整体错 16px。
# 只有"用格属性点名"的件才可能是多格坐标；单格件的小外沿（如某件的顶杆伸到 -1..18）
        # 不该被当成另一格——那样会凭空多出一格重复盒子画在模型外面。
        has_cell_prop = any(prop in props for prop in CELL_AXIS)
        outside = has_cell_prop and any(box[0] < -1e-6 or box[1] < -1e-6 or box[2] < -1e-6
                                        or box[3] > 16.0 + 1e-6 or box[4] > 16.0 + 1e-6 or box[5] > 16.0 + 1e-6
                                        for box in boxes)
        if outside:
            # 整件坐标的格子：偏移从数据里量，不猜属性名。取所有盒的最小角向下取整到 16 的倍数，
# 减回去就是本格坐标，那个倍数就是这一格在整件里的位置（有的件 layer 走 z、有的 px 走 x，
            # 都自动落对轴）。以前按 "layer→y" 硬套，床的碰撞箱就整体错了一格。
            low = [min(box[axis] for box in boxes) for axis in range(3)]
            shift = [16 * int(low[axis] // 16) for axis in range(3)]
            key = f"{shift[1] // 16},{shift[0] // 16},{shift[2] // 16}"
            cells[key] = [[box[0] - shift[0], box[1] - shift[1], box[2] - shift[2],
                          box[3] - shift[0], box[4] - shift[1], box[5] - shift[2]] for box in boxes]
        else:
            cells[key] = [[box[0], box[1], box[2], box[3], box[4], box[5]] for box in boxes]
        owners[key] = candidate

    if state:
        key = _cell_key(variant_props(state))
        if key not in owners:
            live = shipped_cells(name, state)
            boxes = [list(box) for group in (live or {}).values() for box in group]
            if boxes:
                cells[key] = boxes
                owners[key] = state
    return cells, owners
def piece_overlay(name: str, state: str | None) -> list[dict]:
    """The other block position this piece covers, with the hitbox the game gives it there.

    A human ladder is one block with half=lower and another with half=upper, and the model drawn on
    either one spans both. Showing only the selected state's boxes read as "the upper half has no
    collision"; drawing the companion at its offset, read-only, is what the game looks like.
    """
    if not state:
        return []
    props = variant_props(state)
    for prop, value in sorted(props.items()):
        if value not in STACK_LEVELS:
            continue
        level = STACK_LEVELS[value]
        companions: list[dict] = []
        for other in variant_states(name):
            other_props = variant_props(other)
            other_value = other_props.get(prop)
            if other_value == value or other_value not in STACK_LEVELS:
                continue
            # the companion is the same piece: everything else about the state must match
            if any(other_props.get(key) != wanted for key, wanted in props.items() if key != prop):
                continue
            cells = shipped_cells(name, other)
            boxes = [list(box) for group in (cells or {}).values() for box in group]
            if not boxes:
                continue
            companions.append({"state": other, "prop": prop, "value": other_value,
                               "offset": [0, (STACK_LEVELS[other_value] - level) * 16, 0],
                               "boxes": boxes})
        return companions
    return []
def piece_game_cells(name: str, cells: dict, owners: dict, state: str | None) -> dict:
    """The game's boxes for each cell, read from the state that owns that cell."""
    out: dict[str, list] = {}
    for key, boxes in cells.items():
        owner = (owners or {}).get(key) or state
        if not owner:
            continue
        shipped = shipped_cells(name, owner) or {}
        local = shipped.get(key)
        if local is None:
            local = shipped.get("0,0,0")
        if local is None and len(shipped) == 1:
            local = next(iter(shipped.values()))
        if local:
            out[key] = [list(box) for box in local]
    return out
def unsynced_cells(name: str) -> int:
    """How many of this block's cells a saved override moves away from the game's own shape.

    Zero when nothing was tuned, when the game has no reading (unknown is not different), or when
    the tuned cells already match — the same rule the inspector chip and collision-diff use.
    """
    entry = load_overrides(paths.OVERRIDES).get(name) or {}
    if not entry.get("cells") and not entry.get("variants"):
        return 0
    total = 0
    # 覆盖可以按变体存（S.state 有值时 saveCell 就写在 variants 里），所以逐状态算。
    for state in [None] + list((entry.get("variants") or {}).keys()):
        sub = state_entry(entry, state)
        if not sub.get("cells"):
            continue
        game = game_cells(name, state)
        if not game:
            continue
        cells, _applied = apply_state(name, game, state)
        total += len(diff_game(cells, game, state))
    return total
def _placement_item(placements: list, state: str) -> str | None:
    """Which item puts this look down? Several items may share one block and differ by state."""
    props = {name: value for name, _, value in (part.partition("=") for part in state.split(",")) if name}
    for entry in placements or []:
        wanted = {name: value for name, _, value in
                  (part.partition("=") for part in (entry.get("state") or "").split(",")) if name}
        if wanted and all(props.get(name) == value for name, value in wanted.items()):
            names = entry.get("names") or {}
            return names.get("zh_cn") or names.get("en_us") or entry.get("item")
    return None
def _row_for(name: str, entry: dict, overrides: dict) -> dict:
    """一条列表行：变体分组是这个调用里最贵的一段，按方块缓存。"""
    artifact = artifact_path(name).is_file()
    cells = entry.get("cells") or []
    grouped = shape_variants_for(name)
    placement = (entry.get("placements") or [])
    grouped = [{"label": g["label"], "state": g["state"], "count": g.get("count", 1),
                "looks": g.get("looks") or [],
                "item": _placement_item(placement, g["state"])}
               for g in grouped] if len(grouped) > 1 else []
    artifact_model = None
    if artifact and not (entry.get("shipped") or {}).get("boxes"):
        try:
            artifact_model = Path(load_artifact(name)["model"]).name
        except Exception:  # a half-written artifact still lists; it just has no source chip
            artifact_model = None
    return {
        "name": name,
        "title": (entry.get("names") or {}).get("zh_cn") or (entry.get("names") or {}).get("en_us") or name,
        "names": entry.get("names") or {},
        "placements": entry.get("placements") or [],
        # 没有物品形态的方块（吊绳只有放置态）也要有缩略图：/api/thumb 会退回网格光栅化。
        "icon": bool(entry.get("icon_item")) or bool(entry.get("solvable")),
        "cells": len(cells),
        "boxes": entry.get("boxes") or 0,
        "model": Path(entry["models"][0]).name if entry.get("models") else "",
        "overridden": len((overrides.get(name) or {}).get("cells") or {}),
        "playerFacing": bool(entry.get("playerFacing", True)),
        "internal": bool(entry.get("internal")),
        "orphan": bool(entry.get("orphan")),
        "shipped": entry.get("shipped"),
        "status": ("orphan" if entry.get("orphan") else "game" if (entry.get("shipped") or {}).get("boxes") else
                   "artifact" if artifact else "unsolved"),
        "kind": "block",
        "solvable": bool(entry.get("solvable")),
        "artifactModel": artifact_model,
        # 列表上先给一个总览：这个方块的调参有没有进方块类（只算游戏有读数的）。
        "unsynced": unsynced_cells(name),
        # 变体折叠在方块下面：只列"玩家会看到的状态"，并且只列正面（facing=north）——
        # 东西南北四种朝向是同一块东西，把它们铺进列表只是噪声。
        "states": [s for s in variant_states(name) if variant_props(s).get("facing", "north") == "north"],
        # 形状相同的状态合成一组（换贴图、加一本书都不算新变体）：列表只显示这些组。
        "variants": grouped,
    }
