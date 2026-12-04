"""Shapes and variant rows: which states share a silhouette, and how each row is named."""
from __future__ import annotations

import functools
import json
import math
import re
from pathlib import Path
from PIL import Image

from engine import project as project_paths
from engine.project import ROOT, resolve_texture
from engine import variant_labels
from engine.mesh.files import load_model, resolve_ref
from engine.mesh.geometry import quad_positions, rotate_corners, variant_matrix
from engine.mesh.states import blockstate, blockstate_parts, face_textures, model_geometry, variant_props, variant_states
def shape_key(state: str) -> tuple:
    """Variants are looks, not states: what counts is geometry, checked by the caller.

    layer/column/row pick a cell and facing spins the piece -- neither is a look. Numeric
    properties are NOT dropped here either: a camp book's count=3 is another model with another
    silhouette, and only the geometry signature decides whether two states look the same.
    """
    return ()
def shape_variants(block_id: str) -> list[dict]:
    """One entry per distinct look: identical silhouettes merge, cell selectors and facing never split.

    Variants blocks are grouped by geometry; multipart blocks (a coin pile's 964 conditional parts)
    become one variant per distinct model, because there is no state key to pick them by otherwise.
    """
    data = blockstate(block_id)
    if not data["variants"] and data["multipart"]:
        addressed = _cell_addressed_variants(block_id, data["multipart"])
        if addressed:
            return _drop_identical_rows(block_id, addressed)
        return _drop_identical_rows(block_id, _multipart_variants(block_id, data["multipart"]))
    states = variant_states(block_id)
    if len(states) <= 1:
        return [{"state": states[0] if states else "默认", "label": "默认", "states": states or ["默认"]}]
    groups: dict[tuple, dict] = {}
    for state in states:
        # 行 = 形状，不是贴图：格子属性在这里必须忽略（告示板板 27 格不是 27 个变体），
        # 而"同一副骨架换了贴图"（负尺寸壳件暗/亮、硬币金/银/铜）是同一行里的另一种外观——
        # 归到 looks 里，由页面单独切换。把贴图碎片拆成行，列表就会被 240 个硬币模型淹掉。
        parts = blockstate_parts(block_id, state, cells=False)
        # 朝向必须进签名：对称度高的模型四个朝向网格相同（下面的 _drop_identical_rows 会把它们
        # 并回一行），而不对称件/单格件/桶类件这种不对称件每个方向的碰撞和外形都不同——把朝向丢掉，
        # 界面就只剩"各朝向"一行，用户再也选不到朝东那一套盒子。
        signature = tuple((model_geometry(model), round(x_deg, 2), round(y_deg, 2))
                          for model, x_deg, y_deg, _layer in parts)
        look = tuple(face_textures(model) for model, _x, _y, _layer in parts)
        entry = groups.get(signature)
        if entry is None:
            groups[signature] = {"state": state, "states": [state], "changed": variant_props(state),
                                "look_groups": {look: [state]}}
        else:
            entry["states"].append(state)
            entry["look_groups"].setdefault(look, []).append(state)
    rows = _label_groups(block_id, list(groups.values()))
    return _drop_identical_rows(block_id, rows)
def mesh_signature(block_id: str, state: str) -> tuple:
    """What the user can actually tell apart: the quads of the row's own state.

    Rows are grouped by *source* geometry and rotation, but two different sources can bake to the
    same picture (a low fence's east=true and west=true are the same rails turned a quarter and
    back). Listing both means the user sees two rows they cannot distinguish, so the second is
    merged into the first and its states ride along.
    """
    from engine.mesh.api import build_block_mesh
    quads = build_block_mesh(block_id, state, assemble=True).get("quads") or []
    # 位置 + uv：壁画 artwork=0/1、硬币 stage、浆果串长度这些行骨架相同、贴图不同，
    # 只比位置会把它们并成一行，用户就再也选不到另一张画。
    out = []
    for quad in quads:
        pos = tuple(round(c, 2) for point in quad["pos"] for c in point)
        uv = tuple(round(c, 2) for pair in (quad.get("texel") or quad.get("uv") or []) for c in pair)
        out.append(pos + uv + (str(quad.get("texture") or quad.get("sprite") or ""),))
    # 贴图完全相同的两行也可能是"亮/灭"两种状态：火焰是元素的 light_emission 决定的，
    # 网格看不出来，图标合成层却按状态补火焰层。只比网格会把亮态那一行并掉。
    emission = []
    for model_id, _x, _y, _layer in blockstate_parts(block_id, state, cells=False):
        model = load_model(model_id)
        emission.extend(int(el.get("light_emission") or 0) for el in (model.get("elements") or []))
    return tuple(sorted(out)) + (tuple(sorted(emission)),)
def _rotated_points(points: list[tuple], quarter: int, centre: tuple[float, float]) -> list[tuple]:
    """Turn a mesh about its own centre by quarter turns; used to spot rotation-symmetric pieces."""
    import math

    angle = math.pi / 2 * quarter
    cos, sin = math.cos(angle), math.sin(angle)
    cx, cz = centre
    out = []
    for x, y, z, u, v, sprite in points:
        dx, dz = x - cx, z - cz
        out.append((round(cx + dx * cos + dz * sin, 2), y, round(cz - dx * sin + dz * cos, 2), u, v, sprite))
    return out
def mesh_canonical(block_id: str, state: str) -> tuple:
    """The row's mesh up to a quarter turn: a flat board's four facings are one look, a part block's are four.

    Grouping by source geometry keeps every facing apart; merging back by exact quads keeps them
    apart too, because a 90° turn moves every number. What decides is whether the turned mesh
    lands on itself: symmetric pieces collapse to one row, an entrance hole or a slanted ladder
    does not.
    """
    from engine.mesh.api import build_block_mesh
    quads = build_block_mesh(block_id, state, assemble=True).get("quads") or []
    if not quads:
        return ()
    points = []
    for quad in quads:
        uv = tuple(round(c, 2) for pair in (quad.get("texel") or quad.get("uv") or []) for c in pair)
        sprite = str(quad.get("texture") or quad.get("sprite") or "")
        for point in quad["pos"]:
            points.append((round(point[0], 2), round(point[1], 2), round(point[2], 2),
                           uv[0] if uv else 0.0, uv[1] if uv else 0.0, sprite))
    lo = [min(p[axis] for p in points) for axis in range(3)]
    hi = [max(p[axis] for p in points) for axis in range(3)]
    centre = ((lo[0] + hi[0]) / 2, (lo[2] + hi[2]) / 2)
    best = None
    for quarter in range(4):
        turned = tuple(sorted(_rotated_points(points, quarter, centre)))
        if best is None or turned < best:
            best = turned
    emission = []
    for model_id, _x, _y, _layer in blockstate_parts(block_id, state, cells=False):
        model = load_model(model_id)
        emission.extend(int(el.get("light_emission") or 0) for el in (model.get("elements") or []))
    return (best or ()) + (tuple(sorted(emission)),)
def _drop_identical_rows(block_id: str, rows: list[dict]) -> list[dict]:
    seen: dict[tuple, dict] = {}
    out: list[dict] = []
    for row in rows:
        state = row.get("state")
        if not state:
            out.append(row)
            continue
        try:
            signature = mesh_signature(block_id, state)
        except Exception:  # noqa: BLE001 - a row we cannot render is still worth showing
            out.append(row)
            continue
        if not signature:
            out.append(row)
            continue
        first = seen.get(signature)
        if first is None:
            seen[signature] = row
            out.append(row)
            continue
        first.setdefault("states", [])
        for other in row.get("states") or []:
            if other not in first["states"]:
                first["states"].append(other)
        first.setdefault("look_groups", {})
        for look, states in (row.get("look_groups") or {}).items():
            first["look_groups"].setdefault(look, []).extend(states)
    return out
def _cell_addressed_variants(block_id: str, parts: list) -> list[dict] | None:
    """Pieces that name their own block position through px/py: one variant per facing.

    The piece is a 3x3 of nine blocks. Every part condition carries px/py, so grouping by
    part model produced eight "variants" that differ only by which cell they describe - and the
    ones for a non-centre cell draw that cell s model, which sits lower than the piece. In game the
    block has four looks: its four facings. The rows are those four, each anchored on the centre
    cell, and the cell itself is a collision detail, not a look.
    """
    addressed = any("px" in props or "py" in props for props, _value in parts)
    if not addressed:
        return None
    groups: dict[str, dict] = {}
    for props, value in parts:
        entries = value if isinstance(value, list) else [value]
        facing = str(props.get("facing", "north"))
        centre = str(props.get("px", "")) in ("", "1") and str(props.get("py", "")) in ("", "0")
        state = ",".join(f"{name}={props[name]}" for name in sorted(props))
        group = groups.setdefault(facing, {"states": [], "centre": None})
        if state not in group["states"]:
            group["states"].append(state)
        for entry in entries:
            if not isinstance(entry, dict) or "model" not in entry:
                continue
            if centre and group["centre"] is None:
                group["centre"] = {"state": state, "model": entry["model"]}
    out = []
    for facing, group in sorted(groups.items()):
        centre = group["centre"]
        if centre is None:
            continue
        out.append({"state": centre["state"], "states": group["states"],
                    "changed": {"facing": facing}, "look_groups": {}})
    # px/py 是格地址，不该出现在行名里：这一支的行只有方向，取标签的第一段。
    labelled = _label_groups(block_id, out, skip={"px", "py"}) if out else []
    for entry in labelled:
        head = str(entry.get("label", "")).split(" · ")[0].strip()
        if head:
            entry["label"] = head
    return labelled or None
def _multipart_variants(block_id: str, parts: list) -> list[dict]:
    groups: dict[tuple, dict] = {}
    for props, value in parts:
        entries = value if isinstance(value, list) else [value]
        for entry in entries:
            if not isinstance(entry, dict) or "model" not in entry:
                continue
            # 同样按形状分组：硬币的 241 个模型只有 34 副骨架，其余是金属配色的贴图碎片。
            x = round(float(entry.get("x", 0)), 2)
            y = round(float(entry.get("y", 0)), 2)
            signature = (model_geometry(entry["model"]), x, y)
            look = (face_textures(entry["model"]), x, y)
            state = ",".join(f"{name}={props[name]}" for name in sorted(props))
            if signature in groups:
                groups[signature]["states"].append(state)
                groups[signature]["look_groups"].setdefault(look, []).append(state)
                continue
            groups[signature] = {"state": state, "states": [state], "changed": dict(props),
                                 "look_groups": {look: [state]}}
    return sorted(_label_groups(block_id, list(groups.values())),
                  key=lambda group: (group["label"], group["state"]))
def _label_groups(block_id: str, ordered: list, skip: set | None = None) -> list:
    from engine import project as project_paths
    from engine import variant_labels
    table = variant_labels.words(project_paths.ROOT)
    spec = variant_labels.spec_for(project_paths.ROOT, block_id)

    def label_of(entry: dict, keep_numbers: bool, skip: set | None = None) -> str:
        # 顺序固定：方块自己的规则 → 项目通用措辞 → name=value。反过来会让专属规则永远不生效。
        readable = variant_labels.generic_label(entry["states"], table, skip=skip)
        if not readable and not skip:
            readable = variant_labels.label_for(entry["states"], spec)
        if readable:
            return readable
        parts = []
        for name in sorted(entry["changed"]):
            values = sorted({variant_props(state).get(name, "") for state in entry["states"]})
            if name == "facing":
                continue
            if all(value.isdigit() for value in values) and not keep_numbers:
                continue
            parts.append(name + "=" + "/".join(values))
        return ",".join(parts) or "默认"

    # 行名不重复外观已经说过的属性：负尺寸壳件的行叫"吊顶"，level 交给外观选择器。
    def varying_of(entry: dict) -> set:
        look_groups = list((entry.get("look_groups") or {}).values())
        if len(look_groups) < 2:
            return set()
        reps = [{name: value for name, value in (part.partition("=")[::2]
                                                for part in (states[0] if states else "").split(",")) if name}
                for states in look_groups]
        return {name for name in (reps[0] if reps else {})
                if len({rep.get(name) for rep in reps}) > 1}

    skips = [varying_of(entry) for entry in ordered]
    base = [label_of(entry, keep_numbers=False, skip=skip) for entry, skip in zip(ordered, skips)]
    counts = {label: base.count(label) for label in set(base)}
    for entry, label, skip in zip(ordered, base, skips):
        entry["label"] = label_of(entry, keep_numbers=True, skip=skip) if counts[label] > 1 else label
        entry["count"] = len(entry["states"])
    seen: dict[str, int] = {}
    for entry in ordered:
        label = entry["label"]
        seen[label] = seen.get(label, 0) + 1
        if seen[label] > 1:
            entry["label"] = f"{label} · {seen[label]}"
    # 一行里的"另一种外观"：形状相同、面采的贴图不同（暗/亮、金/银/铜）。
    # 外观不参与分组长短，只决定这一行画哪一张；只有一种外观时不出选择器。
    for entry in ordered:
        varying = varying_of(entry)
        look_groups = list((entry.pop("look_groups", None) or {}).values())
        if len(look_groups) < 2:
            entry["looks"] = []
            continue
        # 只念"外观之间真正不同的属性"：负尺寸壳件两副外观只差 level，就不必重复 attach/mode。
        looks = []
        look_seen: dict[str, int] = {}
        for look_states in sorted(look_groups, key=lambda states: states[0]):
            label = variant_labels.generic_label(look_states, table, only=varying or None) or "外观"
            look_seen[label] = look_seen.get(label, 0) + 1
            if look_seen[label] > 1:
                label = f"{label} · {look_seen[label]}"
            looks.append({"state": look_states[0], "states": look_states, "label": label})
        entry["looks"] = looks
    return ordered
