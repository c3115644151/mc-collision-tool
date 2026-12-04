"""states layer of the mesh engine (see ARCHITECTURE.md)."""
from __future__ import annotations

import functools
import io
import json
import math
import re
from pathlib import Path
from PIL import Image

from engine import project as project_paths
from engine.project import ROOT, resolve_texture

from engine.mesh.constants import CELL_PROPS, FACE_CORNERS, _BLOCKSTATE, _FACE_TEXTURES, _GEOMETRY, _PARTS
from engine.mesh.files import load_model
from engine.mesh.geometry import quad_positions, rotate_corners
def state_models(block_id: str) -> list[str]:
    """Every distinct model the blockstate can point at (variants and multipart alike)."""
    path = project_paths.assets_root() / "blockstates" / f"{block_id.split(':')[-1]}.json"
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8")
    names = re.findall(r'"model"\s*:\s*"([^"]+)"', text)
    seen: list[str] = []
    for name in names:
        if name not in seen:
            seen.append(name)
    return seen
def variant_props(key: str) -> dict[str, str]:
    props = {}
    for part in key.split(","):
        name, _, value = part.partition("=")
        if name:
            props[name] = value
    return props
def representative_props(keys: list[dict]) -> dict[str, str]:
    """One value per property that is a *choice*, and none for properties that describe cells.

    A camp book has six poses, a tea pot three cup counts, and drawing every variant at once is
    what turned them into a pile of overlapping models. Cells are different: a multi-storey piece's layers and
    columns are all real, so those keep every value.
    """
    chosen: dict[str, str] = {}
    for props in keys:
        for name, value in props.items():
            if name in CELL_PROPS:
                continue
            chosen.setdefault(name, value)
    if any(props.get("facing") == "north" for props in keys):
        chosen["facing"] = "north"
    return chosen
def variant_states(block_id: str) -> list[str]:
    """The blockstate's own state keys, in file order, so a variant can be chosen by name.

    Multipart blocks list parts rather than states; they get a single key because their
    conditional parts describe one standing piece, not alternative looks.
    """
    path = project_paths.assets_root() / "blockstates" / f"{block_id.split(':')[-1]}.json"
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    variants = data.get("variants") or {}
    if variants:
        return list(variants)
    return ["默认"]
def face_textures(model_id: str) -> tuple:
    """Which sheets each face of a model actually samples, resolved through the texture map.

    Two models with the same silhouette look different exactly when their faces read different
    sheets: party lights dark/lit are that case. A texture entry that no face uses (a plugin sheet,
    a particle alias) must not count, or every cosmetic fragment turns into a variant row.
    """
    if model_id in _FACE_TEXTURES:
        return _FACE_TEXTURES[model_id]
    try:
        model = load_model(model_id)
        textures = model.get("textures") or {}
        refs = []
        for element in model.get("elements") or []:
            for face in (element.get("faces") or {}).values():
                ref = face.get("texture")
                if not ref:
                    continue
                seen = set()
                key = ref[1:] if ref.startswith("#") else ref
                while key in textures and key not in seen:
                    seen.add(key)
                    key = str(textures[key])
                refs.append(key)
        signature = tuple(sorted(refs))
    except Exception:
        signature = ()
    _FACE_TEXTURES[model_id] = signature
    return signature
def model_geometry(model_id: str) -> tuple:
    """A model's silhouette, rounded — same numbers means the same look, whatever the texture.

    Deliberately does not build the atlas: this runs once per state while the block index loads,
    and packing textures there made the list take fourteen seconds.
    """
    if model_id in _GEOMETRY:
        return _GEOMETRY[model_id]
    try:
        model = load_model(model_id)
        if model.get("loader") or not model.get("elements"):
            _GEOMETRY[model_id] = ()
            return ()
        points = []
        for element in model["elements"]:
            for face in FACE_CORNERS:
                if face not in (element.get("faces") or {}):
                    continue
                corners = quad_positions(element, face)
                if corners:
                    points.extend(rotate_corners(corners, element.get("rotation")))
        signature = tuple(sorted(tuple(round(value, 2) for value in point) for point in points))
    except Exception:
        signature = ()
    _GEOMETRY[model_id] = signature
    return signature
def blockstate(block_id: str) -> dict:
    """One blockstate file, parsed once: variants with pre-parsed props, plus multipart parts.

    The index asks every block for its shape groups; re-parsing 108 variant keys per state made the
    list take seconds. Props are parsed here, once per file.
    """
    name = block_id.split(":")[-1]
    if name in _BLOCKSTATE:
        return _BLOCKSTATE[name]
    path = project_paths.assets_root() / "blockstates" / f"{name}.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    variants = [(variant_props(key), value) for key, value in (data.get("variants") or {}).items()]
    multipart = []
    for part in data.get("multipart") or []:
        when = part.get("when") or {}
        # when 的值有三种写法：字符串、布尔、以及 "2|3|...|16" 这种多选。多选不是"不支持"，
# 是原版的标准写法（多选条件共用一条 when 条目）。丢掉它等于把一个
        # 真实存在的状态判成"blockstate 没这一条"。
        props = {prop: ("true" if value is True else "false" if value is False
                        else tuple(str(item) for item in value) if isinstance(value, list)
                        else str(value))
                 for prop, value in when.items()}
        multipart.append((props, part.get("apply")))
    entry = {"variants": variants, "multipart": multipart, "exists": bool(data)}
    _BLOCKSTATE[name] = entry
    return entry
def blockstate_parts(block_id: str, state: str | None = None,
                     cells: bool = True) -> list[tuple[str, float, float, float | None]]:
    """The parts the chosen state draws: variants pick one look, multipart picks every matching part.

    Multipart conditions are evaluated, not ignored: a coin pile lists 964 conditional parts covering
    every coin type, style and stage, and drawing them all put six piles on top of each other. The
    selected properties come from the state key when one is given, otherwise from one representative
    value per property.
    """
    cache_key = (block_id, state, cells)
    if cache_key in _PARTS:
        return _PARTS[cache_key]
    data = blockstate(block_id)
    raw: list[tuple[str, float, float, float | None]] = []

    def add(entry, props: dict) -> None:
        if isinstance(entry, list):
            for item in entry:
                add(item, props)
            return
        if not isinstance(entry, dict) or "model" not in entry:
            return
        layer = props.get("layer")
        raw.append((entry["model"], float(entry.get("x", 0)), float(entry.get("y", 0)),
                    float(layer) if layer not in (None, "") else None))

    variants = data["variants"]
    if variants:
        chosen: dict[str, str] | None = None
        if state:
            props = variant_props(state)
            # 先按状态的全部属性选（含格子属性）：告示板板/衣橱/按木种变体的变体是按格列的，
            # 忽略 layer/column/row 就把 27 个格子的模型同时画出来（一格 7 面变 216 面）。
            def matches_found(selection: dict[str, str]) -> bool:
                return any(all(props.get(name) in (None, wanted) for name, wanted in selection.items())
                           for props, _value in variants)

            chosen = dict(props) if (cells and matches_found(props)) else None
            if chosen is None and not cells:
                # 拼整件视图（cells=False）问的是"这个朝向的整件"，格子属性必须丢掉才配得上
                # 每一条按格列的变体；不丢就等于拿一个格子的状态去要整件，一条也对不上。
                without_cells = {name: value for name, value in props.items() if name not in CELL_PROPS}
                chosen = without_cells if matches_found(without_cells) else None
            if chosen is None:
                # 只有"变体键里根本没有格子属性"（一件家具一个模型）时才允许忽略格子再选一次。
                # 变体键里写了 layer/column/row 却对不上，说明这个状态在 blockstate 里没有条目：
                # 原版会给它 missing model，工具不能拿"某个差不多"的变体冒充它。
                keyed_by_cells = any(name in CELL_PROPS for props, _value in variants for name in props)
                if not keyed_by_cells:
                    without_cells = {name: value for name, value in props.items() if name not in CELL_PROPS}
                    chosen = without_cells if matches_found(without_cells) else None
        if chosen is None and state:
            # 状态给了却一条变体都对不上：原版给 missing model。画"整块的代表变体"是谎报。
            return []
        if chosen is None:
            chosen = representative_props([props for props, _value in variants])
        for props, value in variants:
            if all(props.get(name) in (None, wanted) for name, wanted in chosen.items()):
                add(value, props)
    elif data["multipart"]:
        chosen = None
        if state:
            # 状态点名了哪一格就画哪一格：这些方块的 multipart 条件本身带 layer/column/row，
            # 游戏对同一个状态只烤出那一格。cells=False 是"拼整件"视图：那时才故意忽略格子属性。
            props = variant_props(state)
            keyed_by_cells = any(name in CELL_PROPS for condition, _apply in data["multipart"] for name in condition)
            chosen = {name: value for name, value in props.items()
                      if (cells and keyed_by_cells) or name not in CELL_PROPS}
        if chosen is None and state and keyed_by_cells:
            return []
        if chosen is None:
            chosen = representative_multipart(data["multipart"])
        for props, value in data["multipart"]:
            if multipart_matches(props, chosen):
                add(value, props)
    # 同一模型在多条变体/朝向里重复出现，只保留一次。但朝向不能一律取原始那条：
    # 指定了状态时，那条状态自己的 y 旋转就是它该有的姿态（选“朝东”却画朝北，
    # 会让图上的模型和游戏里的形状对不上）；只有不指定状态（整件拼装）时才按 |y| 最小取。
    # 去重的键必须是"模型 + 旋转"：分件的四条边用同一个侧板模型，只是 y 各不相同，
    # 按模型名去重会把东/南/西三条边并成一条（一格 22 面变 14 面）。
    picked: dict[tuple, tuple[str, float, float, float | None]] = {}
    for item in raw:
        model, x_deg, y_deg, layer = item
        key = (model, round(x_deg, 3) % 360, round(y_deg, 3) % 360)
        current = picked.get(key)
        if current is None:
            picked[key] = item
        elif not state and abs(y_deg) < abs(current[2]):
            picked[key] = item
    result = list(picked.values())
    _PARTS[cache_key] = result
    return result
def state_covered(block_id: str, state: str) -> bool:
    """Whether the blockstate actually has an entry for this state.

    A state the blockstate does not cover gets the missing model in game. That is a data defect in
    the assets, not a renderer difference, and the parity report has to be able to say so.
    """
    return bool(blockstate_parts(block_id, state))
def multipart_matches(props: dict, chosen: dict) -> bool:
    """Does a multipart condition apply, given one value per property?"""
    for name, value in props.items():
        wanted = chosen.get(name)
        if wanted is None:
            continue
        if isinstance(value, tuple):
            # 多选：任何一个对上都算命中
            if wanted not in value:
                return False
            continue
        alternatives = str(value).split("|")
        if wanted not in alternatives:
            return False
    return True
def representative_multipart(parts: list) -> dict:
    """One value per property so exactly the parts of one look match.

    Coin piles carry style, composition, stage, packed and pouch; refusing to choose means every
    combination matches and every model is drawn at once. The default look is the part with the most
    geometry -- a coin pile's stage 0 model is empty, so "first entry" would open a blank viewport.
    """
    best: dict | None = None
    best_size = -1
    unpacked = [props for props, _value in parts if props.get("packed") == "false"]
    for props, value in parts:
        # 钱堆有两种形态：散堆（packed=false）与打包（pouch）。默认看散堆，否则一开就是钱袋。
        if unpacked and props.get("packed") != "false":
            continue
        entries = value if isinstance(value, list) else [value]
        size = 0
        for entry in entries:
            if isinstance(entry, dict) and entry.get("model"):
                try:
                    size += len(load_model(entry["model"]).get("elements") or [])
                except Exception:
                    continue
        if size > best_size:
            best, best_size = dict(props), size
    if best is None:
        return {}
    chosen: dict[str, str] = {}
    for props, _value in parts:
        for name, value in props.items():
            if name in CELL_PROPS:
                continue        # 格子是同一件家具的不同部分，不是互斥选项：全部保留才会拼出整件
            chosen.setdefault(name, best.get(name, value))
    if any(props.get("facing") == "north" for props, _value in parts):
        chosen["facing"] = "north"
    return chosen
