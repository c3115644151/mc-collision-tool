"""变体行：按骨架/外观分组，行名由变体规则决定。"""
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

from engine.studio.piece_states import (
    DIRECTIONS,  _quirks, apply_state,
    default_state, resolve_state, state_entry, variant_label,
)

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
