#!/usr/bin/env python3
"""Collision tuner: edit the solver's boxes by hand, see the shape, save the override.

The solver takes minutes per model and its answer is a starting point, not the truth: a slat
that should not block, a box that is 2px too tall. Re-solving after every edit is therefore not
an option, and editing the Java loses the next regeneration. This tool is the missing middle:
it reads the artifact run.py --json wrote, shows the model and the boxes as three overlaid
projections, lets you change the six numbers of one box, and writes the change to
artwork/overrides/collision_overrides.json -- the same file apply_collision.py and the
gate-collision-overrides test read.

Endpoints
    GET  /                     the page
    GET  /api/blocks           artifacts on disk, with override state
    GET  /api/block?name=ID    resolved cells, three planes, Java per cell
    GET  /api/jobs             solve jobs (the solver runs in the background)
    POST /api/solve            {source, name, res} start a solve that writes an artifact
    POST /api/cell             {block, cell, boxes} replace one cell in the override file
    POST /api/reset            {block, cell?} drop a cell (or the whole block) from the override

Nothing here writes Java: the Java pane is an output of the resolved cells, and pasting it is
the step where a person decides the block class has changed.
"""
from __future__ import annotations
from engine.studio import artifacts, paths
from engine.studio.artifacts import artifact_names, artifact_path, load_artifact
from engine.studio.pieces import (state_entry, apply_state, _labelled_variants, default_state, resolve_state, _quirks, variant_label, label_groups, _lanes_label, _shape_table_variants, shape_variants_for, block_spec, blockstate_stamp, _non_numeric_props, shipped_cells, piece_cells, piece_overlay, piece_game_cells, unsynced_cells, _placement_item, _row_for)
from engine.studio.cells import (without_cell_props, drawn_cells, cell_offsets, declared_anchor, _anchor_candidate, anchor_triple, cell_offset_of, _cell_key, facing_cell, _variant_rotation, bbox_for, model_bbox, property_ranges, grid_offset, model_span, _cells_from_shape_table, _state_string, STACK_LEVELS, CELL_AXES, FACING_OFFSETS, CELL_AXIS, CELL_PROP_NAMES)

import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))


import argparse
import io
import functools
import json
import math
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parent
DEPLOY = Path(__file__).resolve().parent

INDEX = ROOT / "build" / "index" / "blocks.json"

sys.path.insert(0, str(DEPLOY))
from engine.project import collision_overrides, model_sources  # noqa: E402

SOURCES = paths.SOURCES
OVERRIDES = paths.OVERRIDES

sys.path.insert(0, str(TOOLS))

sys.path.insert(0, str(TOOLS / "collision"))
sys.path.insert(0, str(DEPLOY))

from PIL import Image, ImageDraw  # noqa: E402

import base64  # noqa: E402

from engine import project as project_paths  # noqa: E402
from apply_collision import boxes_are_sane, load_overrides, resolve  # noqa: E402
import re  # noqa: E402

from apply_collision import diff_game, game_cells  # noqa: E402
from engine import mesh as block_mesh
from engine import geometry_plugin  # noqa: E402
import uv_probe  # noqa: E402
from engine.studio.index import shipped_shapes  # noqa: E402
from engine.studio.index import normalise_state  # noqa: E402
from engine.mesh import (atlas_png, atlas_png_for_block, build_block_mesh, build_mesh,  # noqa: E402
                        variant_props, variant_states)
from engine.collision.generate import to_java  # noqa: E402
from engine import variant_labels  # noqa: E402
from engine.collision.parse_model import cube_aabb, load_cubes  # noqa: E402

# 三个正交视图，按观察者在哪一侧定义屏幕轴，而不是按"哪个轴看起来顺眼"：
#   front 站在 +z 看 -z：x 向右、y 向上、z 越大越近
#   side  站在 +x 看 -x：z 向左（所以要反向）、y 向上、x 越大越近
#   top   站在 +y 看 -y：x 向右、z 向上（反向）、y 越大越近
VIEWS = {
    "front": ("前视图（从南看）", 0, False, 1, False, 2),
    "side": ("侧视图（从东看）", 2, True, 1, False, 0),
    "top": ("俯视图（从上看）", 0, False, 2, True, 1),
}
VIEW_ORDER = ("front", "side", "top")
VIEW_PX = 512  # 面板宽约 400 px：画小了会被浏览器放大成马赛克
GRID_STEP = 16.0

_CUBES: dict[str, tuple[float, list]] = {}








def parsed_cell(cell: str) -> tuple[int, int, int]:
    parts = [int(v) for v in cell.split(",")]
    if len(parts) != 3:
        raise ValueError(f"cell {cell!r}: expected gx,gy,gz")
    return parts[0], parts[1], parts[2]


def cubes_for(model: str) -> list:
    key = str(model)
    stamp = Path(key).stat().st_mtime if Path(key).is_file() else 0.0
    cached = _CUBES.get(key)
    if cached and cached[0] == stamp:
        return cached[1]
    cubes = load_cubes(key)
    _CUBES[key] = (stamp, cubes)
    return cubes


def global_boxes(cells: dict) -> list[list[float]]:
    """Cell-local boxes lifted into model space, so one projection covers a multi-cell model."""
    out = []
    for cell, boxes in cells.items():
        gx, gy, gz = parsed_cell(cell)
        offset = (16.0 * gx, 16.0 * gy, 16.0 * gz)
        for box in boxes:
            out.append([box[0] + offset[0], box[1] + offset[1], box[2] + offset[2],
                        box[3] + offset[0], box[4] + offset[1], box[5] + offset[2]])
    return out


def view_bounds(cubes: list, boxes: list) -> tuple[float, float, float, float, float, float]:
    xs, ys, zs = [], [], []
    for aabb in [cube_aabb(cube) for cube in cubes] + list(boxes):
        xs += [aabb[0], aabb[3]]
        ys += [aabb[1], aabb[4]]
        zs += [aabb[2], aabb[5]]
    if not xs:
        return (0.0, 16.0, 0.0, 16.0, 0.0, 16.0)
    return (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))


def view_png(artifact: dict, cells: dict, key: str, px: int = VIEW_PX) -> bytes:
    """One orthographic view of the model with the collision boxes drawn over it.

    ASCII was unreadable: a wall of '*' says nothing about which part of the furniture a box
    swallows. Here the model is flat-shaded per element (so seams stay visible), the boxes are a
    translucent red fill with a bright outline, and both share one pixel scale so the overlay
    sits where it really sits.
    """
    label, h_axis, h_rev, v_axis, v_rev, d_axis = VIEWS[key]
    cubes = cubes_for(artifact["model"])
    boxes = global_boxes(cells)
    bounds = view_bounds(cubes, boxes)
    lo = [bounds[0] - 0.5, bounds[2] - 0.5, bounds[4] - 0.5]
    hi = [bounds[1] + 0.5, bounds[3] + 0.5, bounds[5] + 0.5]
    h_span = hi[h_axis] - lo[h_axis]
    v_span = hi[v_axis] - lo[v_axis]
    scale = px / max(h_span, v_span, 1e-6)
    width = max(1, int(round(h_span * scale)))
    height = max(1, int(round(v_span * scale)))
    image = Image.new("RGB", (width, height), (18, 18, 18))
    draw = ImageDraw.Draw(image, "RGBA")

    def rect(aabb) -> list[float]:
        h0, h1 = aabb[h_axis], aabb[h_axis + 3]
        v0, v1 = aabb[v_axis], aabb[v_axis + 3]
        x0 = (hi[h_axis] - h1) * scale if h_rev else (h0 - lo[h_axis]) * scale
        x1 = (hi[h_axis] - h0) * scale if h_rev else (h1 - lo[h_axis]) * scale
        y0 = (hi[v_axis] - v1) * scale if v_rev else (v0 - lo[v_axis]) * scale
        y1 = (hi[v_axis] - v0) * scale if v_rev else (v1 - lo[v_axis]) * scale
        # 屏幕 y 向下、模型 v 向上，所以翻转一次。
        return [x0, height - y1, x1, height - y0]

    def ticks(axis: int):
        value = math.ceil(lo[axis] / GRID_STEP) * GRID_STEP
        while value < hi[axis] - 1e-9:
            yield value
            value += GRID_STEP

    # 一格一根线：没有它，"这个盒子高了两像素"在画面上没有刻度可对着读。
    for value in ticks(h_axis):
        x = rect([value, 0, 0, value, 0, 0])[0]
        draw.line([(x, 0), (x, height)], fill=(38, 38, 38))
    for value in ticks(v_axis):
        y = rect([0, value, 0, 0, value, 0])[1]
        draw.line([(0, y), (width, y)], fill=(38, 38, 38))

    # 深度从远到近画：近的元素覆盖远的，和眼睛看到的一致。
    for index, cube in enumerate(sorted(cubes, key=lambda c: cube_aabb(c)[d_axis])):
        shade = 72 + (index * 37) % 38
        draw.rectangle(rect(cube_aabb(cube)), fill=(shade, shade + 4, shade + 9),
                       outline=(112, 118, 126))

    for box in boxes:
        # 填充很淡（模型还要透出来），描边给到 2 px：320 px 的视图上，1 px 的边会被缩掉。
        draw.rectangle(rect(box), fill=(255, 64, 64, 34), outline=(255, 96, 96, 255), width=2)

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def views_payload(name: str, artifact: dict, cells: dict) -> list[dict]:
    """URLs, not pixels: the browser caches <img> per URL, and a stale view is a false reading."""
    token = f"{int(artifact_path(name).stat().st_mtime)}-{int(paths.OVERRIDES.stat().st_mtime) if paths.OVERRIDES.is_file() else 0}"
    return [{"key": key, "label": VIEWS[key][0],
             "url": f"/api/view?name={quote(name)}&view={key}&v={token}"} for key in VIEW_ORDER]




def java_payload(name: str) -> dict:
    """Where this block's collision shape lives in Java: file, line, and the constant names.

    "The tuning is not in the block class" is only useful if the reader can get there; this finds
    the declarations the shape comes from (a constants block, a SHAPES array, a shapeFor switch).
    Read-only: it reports lines, it never edits them.
    """
    entry = index_blocks().get(name) or {}
    shape = shipped_shapes().get(name) or {}
    klass = shape.get("class") or entry.get("class")
    result = {"name": name, "class": klass, "file": None, "lines": []}
    if not klass:
        return result
    source_root = project_paths.ROOT / "src/main/java"
    path = None
    for candidate in source_root.rglob(f"{klass}.java"):
        path = candidate
        break
    if path is None:
        return result
    result["file"] = str(path.relative_to(project_paths.ROOT)).replace("\\", "/")
    patterns = (
        ("constant", re.compile(r"\b(?:private|public|protected)?\s*static\s+final\s+VoxelShape\s+(\w+)")),
        ("array", re.compile(r"\bVoxelShape\[\]\s+(\w+)")),
        ("switch", re.compile(r"shapeFor\s*\(|switch\s*\(\s*state\.getValue")),
    )
    # 形状常常不住在方块类里：*CollisionShapes.java 才是常量表（公告栏、挂件、细高件都是这样）。
    base = klass[:-len("Block")] if klass.endswith("Block") else klass
    sources = [path] + sorted(p for p in source_root.rglob(f"{base}*Shapes.java"))
    seen = set()
    for source in sources:
        for number, text in enumerate(source.read_text(encoding="utf-8").splitlines(), start=1):
            for kind, pattern in patterns:
                match = pattern.search(text)
                if not match:
                    continue
                label = match.group(1) if match.groups() else "shapeFor"
                key = (source.name, number)
                if key in seen:
                    break
                seen.add(key)
                result["lines"].append({
                    "file": str(source.relative_to(project_paths.ROOT)).replace("\\", "/"),
                    "line": number, "kind": kind, "name": label, "text": text.strip()[:120]})
                break
    return result


def uv_payload(name: str, threshold: float = 0.2) -> dict:
    """Where each face of this block's own model samples the texture (uv_probe).

    "This face is white" is a question about the asset until the uv says otherwise; the studio
    answers it with numbers instead of a screenshot argument.
    """
    entry = index_blocks().get(name) or {}
    models = entry.get("models") or []
    if not models:
        artifact = load_artifact(name)
        models = [artifact.get("model") or ""]
    for model_id in models:
        if not model_id:
            continue
        try:
            report = uv_probe.probe(model_id, threshold)
        except Exception as error:  # a broken model must not take the inspector down
            return {"name": name, "model": model_id, "error": str(error), "pale": [], "faces": [],
                    "quirks": _quirks(name)}
        if report.get("faces"):
            report["name"] = name
            report["quirks"] = _quirks(name)
            return report
    return {"name": name, "model": models[0] if models else None, "faces": [], "pale": [],
            "quirks": _quirks(name), "note": "no model with packed textures"}















# Properties that split one piece across two block positions, and where each value sits.
# vanilla calls them half/part; a mod may add its own, and the rule is only used when the property
# exists and both values are known.




















# 多格方块的格偏移跟着朝向转，规则由方块自己定（ArchBlock.rotateOffset：dx=槽位，dz=深度）。
# 键仍是 "层,列,行"（level→y、column→x、row→z），但列/行由旋转后的世界偏移反推，
# 这样页面按 cellOrigin 抬盒子时，抬的就是游戏里那一格的位置。

























def block_payload(name: str, state: str | None = None) -> dict:
    state = resolve_state(name, state) or default_state(name)
    states = [s for s in variant_states(name) if variant_props(s).get("facing", "north") == "north"] \
        or variant_states(name)
    # 页面给的可能是变体标签（"默认"/"朝东"），不是属性串。拿标签去做格分组会让朝向、格子全部
    # 落空（床的盒子因此散在模型外面）；先换成该行自己的代表状态。
    if state and "=" not in str(state):
        for group in shape_variants_for(name):
            if group.get("label") == state or state in (group.get("states") or []):
                state = group.get("state") or state
                break
    if state is None and states:
        state = states[0]
    placements = (index_blocks().get(name) or {}).get("placements") or []
    game = shipped_cells(name, state)
    if game:
        entry_index = index_blocks().get(name) or {}
        shape = shipped_shapes().get(name) or {}
        cells, entry = apply_state(name, game, state)
        # multipart 的方块没有真正的逐状态（variant_states 只有「默认」），把那个伪状态传进去
        # 会让候选过滤器空转；按 None 走，piece_cells 自己从 multipart 条件里取格。
        piece, owners = piece_cells(name, state)
        cells = piece or cells
        # 游戏自己有形状的方块也一样要报差异：覆盖是叠在游戏那份之上的，叠出不同就是"没落地"。
        # 但多格件的每一格属于它自己的状态：拿当前状态的单格读数去比其余格，会把"游戏 0 盒"
        # 报成没落地（多格件 7 格里有 6 格这样被误报）。
        game_diff = diff_game(cells, piece_game_cells(name, cells, owners, state), state)
        return {
            "name": name,
            "model": (entry_index.get("models") or [""])[0],
            "res": 16,
            "state": state,
            "states": states,
            "variants": _labelled_variants(name, placements),
            "placements": placements,
            "entityParts": entry_index.get("entity_parts") or "",
            "cells": cells,
            "cellStates": owners,
            "anchor": list(anchor_triple(name)),
        # 盒子的本地坐标跟着变体一起转：页面按这个矩阵把 (格偏移 + 盒子) 转到世界系。
        "matrix": _variant_rotation(name, state),
        "cellOffsets": cell_offsets(name, state, cells),
        "cellDrawn": drawn_cells(name, state, cells),
            "piece": piece_overlay(name, state),
            "default": {key: [list(b) for b in boxes] for key, boxes in game.items()},
            "overridden": sorted((entry.get("cells") or {}).keys()),
            "note": entry.get("note", ""),
            "java": {cell: to_java(boxes) for cell, boxes in cells.items()},
            "views": [],
            "problems": [],
            "gameDiff": game_diff,
            "gameKnown": True,
            "source": "game",
            "shapeKind": ("layers" if shape.get("layers") else "approx" if shape.get("approx") else
                          "default" if shape.get("default") else "const"),
        }
    artifact = load_artifact(name)
    base, problems = resolve(artifact, name, load_overrides(paths.OVERRIDES))
    cells, entry = apply_state(name, base, state)
    game = game_cells(name, state)
    game_diff = diff_game(cells, game, state)
    return {
        "name": name,
        "model": artifact["model"],
        "res": artifact.get("res"),
        "state": state,
        "states": states,
        "variants": _labelled_variants(name, placements),
        "placements": placements,
        "entityParts": (index_blocks().get(name) or {}).get("entity_parts") or "",
        "cells": cells,
        "piece": piece_overlay(name, state),
        "default": {key: [list(b) for b in boxes] for key, boxes in artifact.get("cells", {}).items()},
        "overridden": sorted((entry.get("cells") or {}).keys()),
        "note": entry.get("note", ""),
        "java": {cell: to_java(boxes) for cell, boxes in cells.items()},
        "views": views_payload(name, artifact, cells),
        "problems": problems,
        "gameDiff": game_diff,
        "gameKnown": bool(game),
        "source": "artifact",
        "shapeKind": None,
    }


def index_blocks() -> dict[str, dict]:
    """The block index the page lists from: id, names, icon, artifact state.

    Written by deploy/block_index.py. Absent (fresh clone, test fixture) => {} and the list falls
    back to artifacts alone, which is what the tests pin.
    """
    ensure_index()
    if not INDEX.is_file():
        return {}
    try:
        data = json.loads(INDEX.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return {entry["id"]: entry for entry in data.get("blocks", [])}


def _index_inputs() -> list[Path]:
    assets = project_paths.assets_root()
    inputs = [project_paths.ROOT / "build/index/shapes.json"]
    inputs.append(assets / "blockstates")
    artwork = project_paths.ROOT / "artwork/index"
    inputs.extend(artwork.glob("*.json"))
    return inputs


def ensure_index() -> bool:
    """Rebuild the block index when its inputs are newer than it.

    索引是生成物，却决定列表上的"游戏内碰撞"标签。形状转储、blockstate 更新后不重建，
    已经修好的方块会被标成"未求解"（黑白地板 2 就是这么被误报的）。
    """
    if not INDEX.is_file():
        stale = True
    else:
        index_time = INDEX.stat().st_mtime
        stale = False
        for path in _index_inputs():
            if not path.exists():
                continue
            newest = path.stat().st_mtime if path.is_file() else max(
                (child.stat().st_mtime for child in path.glob("*.json")), default=0)
            if newest > index_time:
                stale = True
                break
    if not stale:
        return False
    import block_index
    data = block_index.collect()
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    INDEX.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return True


def model_file(model_id: str) -> Path | None:
    namespace, _, relative = model_id.partition(":")
    if not _:
        namespace, relative = project_paths.mod_id(), model_id
    return ROOT / "src/main/resources/assets" / namespace / "models" / f"{relative}.json"


def solvable_model(entry: dict) -> tuple[str, Path] | None:
    """First model of the block that carries its own elements (vanilla parents are not on disk)."""
    for model_id in entry.get("models") or []:
        path = model_file(model_id)
        if path and path.is_file() and json.loads(path.read_text(encoding="utf-8")).get("elements"):
            return model_id, path
    return None


_THUMBS: dict[str, bytes | None] = {}
_MESHES: dict[tuple[str, float], dict] = {}


def thumb_png(item_id: str) -> bytes | None:
    """The item's own GUI icon, rendered through the generator's camera (not a second opinion).

    A piece with no fitted proxy on disk -- an OBJ model never gets one, the icon
    pipeline only fits JSON cuboid models -- falls back to rasterising the same mesh the viewport
    draws, so the list and the 3D view cannot disagree.
    """
    if item_id in _THUMBS:
        return _THUMBS[item_id]
    from icon_tuner import render_thumb  # heavy import, only needed for thumbnails
    encoded = render_thumb(item_id, size=64)
    data = base64.b64decode(encoded) if encoded else None
    if data is None:
        block = next((name for name, entry in index_blocks().items()
                      if entry.get("icon_item") == item_id), None) or (
            item_id if index_blocks().get(item_id) else None)
        if block:
            # 只有放置形态、没有物品形态的方块也要有缩略图：直接用视口那份网格。
            from mesh_icon import render_mesh_icon
            data = render_mesh_icon(block, 64)
    _THUMBS[item_id] = data
    return data






def mesh_payload(name: str, state: str | None = None, assemble: bool = False,
                 options: dict | None = None) -> dict:
    state = resolve_state(name, state) or default_state(name)
    """The whole piece, assembled from every part the blockstate can show.

    One model file is not the block: a multi-cell piece is six per-cell models, a wide one can be
    twenty-seven, and drawing only the first one is exactly why those pieces looked like a
    single floating plank. Cell models are placed at their own cell offset, so the mesh lines up
    with the collision boxes the inspector lifts by the same offset.
    """
    entry = index_blocks().get(name) or {}
    if (entry.get("entity_parts") and len(block_mesh.variant_states(name)) <= 1
            and not geometry_plugin.describe(name)):
        # 实体渲染件这类方块：blockstate 只有一个物品图标占位，真正铺出来的分件由方块实体渲染器画。
        # 画占位模型会把"一格长的本体 + 两侧延伸"挤成一坨，比不画更误导。
        return {"name": name, "state": state, "quads": [], "obj": [], "atlas": None,
                "entityOnly": True, "entityParts": entry["entity_parts"]}
    stamp = blockstate_stamp(name)
    options = dict(options or {})
    cached = _MESHES.get((name, state, assemble, tuple(sorted(options.items())), stamp))
    if cached is None:
        cached = build_block_mesh(name, without_cell_props(state) if assemble else state, assemble,
                              anchor_triple(name) if assemble else (0, 0, 0), options)
        if not cached.get("quads") and not cached.get("obj"):
            # A blockstate we cannot assemble (missing file, or an all-parent model chain): fall
            # back to the single model that does carry elements, and say so instead of failing.
            picked = solvable_model(entry) if entry else None
            if not picked:
                for model_id in entry.get("models") or []:
                    path = model_file(model_id)
                    if not path or not path.is_file():
                        continue
                    data = json.loads(path.read_text(encoding="utf-8"))
                    if data.get("loader"):
                        return {"name": name, "model": model_id, "quads": [], "obj": True,
                                "loader": data.get("loader"), "atlas": None,
                                "artifact": artifact_path(name).is_file()}
                return {"error": f"{name}: no model with its own elements"}
            cached = build_mesh(picked[0])
        _MESHES[(name, state, assemble, tuple(sorted(options.items())), stamp)] = cached
    return {"name": name, "model": cached["model"], "state": state, "assemble": assemble,
            "options": geometry_plugin.describe(name).get("options") or [],
            "pluginNote": geometry_plugin.describe(name).get("note") or "",
            "quads": cached["quads"],
            "twoSided": cached.get("twoSided"),
            "parts": cached.get("parts"), "partsSource": bool(cached.get("partsSource")),
            "obj": bool(cached.get("obj")),
            "loader": cached.get("loader"),
# 贴图必须跟这份 mesh 是同一份：不同状态用到的贴图集合可以不同（例如液体有无会换贴图），
            # 少了 state，uv 会按另一张图集归一化，采样就落到空白或纸片上。
            "atlas": (f"/api/atlas?name={quote(name)}&state={quote(state or '')}&v={int(stamp)}"),
            "artifact": artifact_path(name).is_file()}




def atlas_png_for(name: str, state: str | None = None) -> bytes | None:
    data = atlas_png_for_block(name, state)
    if data is not None:
        return data
    entry = index_blocks().get(name) or {}
    picked = solvable_model(entry) if entry else None
    if not picked:
        return None
    return atlas_png(picked[0])
























def blocks_payload() -> dict:
    overrides = load_overrides(paths.OVERRIDES)
    index = index_blocks()
    rows = []
    seen = set()
    for name, entry in sorted(index.items()):
        rows.append(cached(("row", name), lambda name=name, entry=entry: _row_for(name, entry, overrides)))
        seen.add(name)
    for name in artifact_names():
        if name in seen:
            continue
        try:
            artifact = load_artifact(name)
            cells = artifact.get("cells", {})
            rows.append({"name": name, "title": name, "names": {}, "cells": len(cells),
                         "boxes": sum(len(v) for v in cells.values()),
                         "model": Path(artifact["model"]).name,
                         "overridden": len((overrides.get(name) or {}).get("cells") or {}),
                         "status": "artifact", "kind": "source", "solvable": False})
        except Exception as error:  # a half-written artifact must not take the list down
            rows.append({"name": name, "title": name, "error": str(error), "kind": "source", "solvable": False})
    return {"blocks": rows, "sources": [str(p.relative_to(paths.SOURCES)) for p in sorted(paths.SOURCES.rglob("*.bbmodel"))],
            "stats": {"withArtifact": sum(1 for r in rows if r.get("status") == "artifact"),
                      "blocks": sum(1 for r in rows if r.get("kind") == "block"),
                      "solvable": sum(1 for r in rows if r.get("kind") == "block" and r.get("solvable")),
                      "sources": sum(1 for r in rows if r.get("kind") == "source")}}


def write_overrides(overrides: dict) -> Path:
    paths.OVERRIDES.parent.mkdir(parents=True, exist_ok=True)
    paths.OVERRIDES.write_text(json.dumps(overrides, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                         encoding="utf-8", newline="\n")
    return paths.OVERRIDES


def save_cell(block: str, cell: str, boxes: list, note: str | None = None,
              state: str | None = None) -> dict:
    game = shipped_cells(block, state)
    known = set(game or {})
    if not known:
        try:
            known = set(load_artifact(block).get("cells", {}))
        except (FileNotFoundError, json.JSONDecodeError):
            known = set()
    if known and cell not in known:
        return {"error": f"cell {cell!r} is not in {block}: {sorted(known)}"}
    problems = boxes_are_sane(boxes)
    if problems:
        return {"error": "; ".join(problems)}
    overrides = load_overrides(paths.OVERRIDES)
    block_entry = overrides.setdefault(block, {})
    if state:
        entry = block_entry.setdefault("variants", {}).setdefault(state, {"cells": {}})
    else:
        entry = block_entry
    entry.setdefault("cells", {})[cell] = [list(box) for box in boxes]
    if note is not None:
        entry["note"] = note
    write_overrides(overrides)
    invalidate_cache(block)
    return {"saved": str(paths.OVERRIDES), "block": block, "cell": cell, "state": state}


def reset_cell(block: str, cell: str | None, state: str | None = None) -> dict:
    overrides = load_overrides(paths.OVERRIDES)
    if block not in overrides:
        return {"removed": False}
    block_entry = overrides[block]
    if state:
        target = (block_entry.get("variants") or {}).get(state) or {}
    else:
        target = block_entry
    if cell:
        (target.get("cells") or {}).pop(cell, None)
        if not target.get("cells") and state:
            (block_entry.get("variants") or {}).pop(state, None)
        elif not target.get("cells") and not block_entry.get("variants"):
            overrides.pop(block)
    elif state:
        (block_entry.get("variants") or {}).pop(state, None)
    else:
        overrides.pop(block)
    if block in overrides and not any(overrides[block].get(key) for key in ("cells", "variants")):
        overrides.pop(block)
    write_overrides(overrides)
    invalidate_cache(block)
    return {"removed": True, "block": block, "cell": cell, "state": state}


JOBS: dict[str, dict] = {}
JOBS_LOCK = threading.Lock()


def _drain(job: dict, proc: subprocess.Popen) -> None:
    assert proc.stdout is not None
    for line in proc.stdout:
        with JOBS_LOCK:
            job["log"] = (job["log"] + line)[-8000:]
    code = proc.wait()
    with JOBS_LOCK:
        job["done"] = True
        job["code"] = code
        job["status"] = "done" if code == 0 and artifact_path(job["name"]).is_file() else "failed"


SOLVE_MODES = {
    # 实测（41 element 的挂架件）：fast 3.8 s / 39 盒，exact 162.3 s / 89 盒。
    # 慢的那个买的是"空气暴露 0%"，不是"能跑"；默认给人快的那条，慢的显式选。
    "fast": ("贴合轮廓（秒级，允许斜体下方透气）", ["--allow-exposure"]),
    "exact": ("零空气暴露（分钟级，盒子更多）", []),
}
DEFAULT_MODE = "fast"


def solve_command(model: Path, out: Path, res: int, mode: str) -> list[str]:
    if mode not in SOLVE_MODES:
        raise ValueError(f"mode must be one of {sorted(SOLVE_MODES)}, got {mode!r}")
    return [sys.executable, "run.py", str(model), "--res", str(res), "--json", str(out),
            "--no-validate", *SOLVE_MODES[mode][1]]


def start_solve(source: str, name: str, res: int, mode: str = DEFAULT_MODE) -> dict:
    model = (paths.SOURCES / source).resolve()
    if not model.is_file():
        return {"error": f"no model at {model}"}
    return _launch(model, name, res, mode)


def start_solve_block(block_id: str, res: int, mode: str = DEFAULT_MODE) -> dict:
    """Solve from the block's own model, so an untouched block can be tuned without a .bbmodel path."""
    entry = index_blocks().get(block_id)
    if not entry:
        return {"error": f"{block_id}: not in the block index (run index-blocks)"}
    picked = solvable_model(entry)
    if not picked:
        return {"error": f"{block_id}: no model with its own elements"}
    model_id, path = picked
    result = _launch(path, block_id, res, mode)
    result["model"] = model_id
    return result


def _launch(model: Path, name: str, res: int, mode: str) -> dict:
    if mode not in SOLVE_MODES:
        return {"error": f"mode must be one of {sorted(SOLVE_MODES)}"}
    out = artifact_path(name)
    with JOBS_LOCK:
        for job in JOBS.values():
            if not job["done"] and job["name"] == name:
                return {"error": f"{name}: already solving", "job": job["id"]}
        job = {"id": uuid.uuid4().hex[:8], "name": name, "source": str(model), "res": res, "mode": mode,
               "started": time.time(), "done": False, "code": None, "status": "running", "log": ""}
        JOBS[job["id"]] = job
    cmd = solve_command(model, out, res, mode)
    proc = subprocess.Popen(cmd, cwd=str(TOOLS / "collision"), stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    job["pid"] = proc.pid
    threading.Thread(target=_drain, args=(job, proc), daemon=True).start()
    return {"job": job["id"], "name": name, "out": str(out)}


def jobs_payload() -> dict:
    with JOBS_LOCK:
        rows = []
        for job in JOBS.values():
            rows.append({key: job[key] for key in ("id", "name", "status", "code", "started", "done", "mode")}
                        | {"elapsed": round(time.time() - job["started"], 1),
                           "tail": job["log"][-1200:]})
        return {"jobs": sorted(rows, key=lambda row: row["started"], reverse=True)}

_CACHE_LOCK = threading.Lock()
_CACHE_GEN = [0]           # 任何写操作 +1；缓存按代失效
_PAYLOAD_CACHE: dict[tuple, tuple] = {}


def invalidate_cache(block: str | None = None) -> None:
    """保存/重置/求解都会改变盒子或模型，之后的相关缓存不再可信。

    只改一个方块时只丢它的条目：整表重建要 8 s，而列表里 116 行有 115 行没变。
    """
    with _CACHE_LOCK:
        if block is None:
            _CACHE_GEN[0] += 1
            _PAYLOAD_CACHE.clear()
            return
        for key in [k for k in _PAYLOAD_CACHE if len(k) > 1 and k[1] == block]:
            _PAYLOAD_CACHE.pop(key, None)


def cached(key: tuple, build):
    """记住一份 payload；命中就省掉整棵变体树的重算（冷启 0.2–1.3 s，暖 0.05–0.2 s）。"""
    with _CACHE_LOCK:
        generation = _CACHE_GEN[0]
        hit = _PAYLOAD_CACHE.get(key)
    if hit and hit[0] == generation:
        return hit[1]
    value = build()
    with _CACHE_LOCK:
        if _CACHE_GEN[0] == generation:      # 构建期间被人清掉了就别写回旧值
            _PAYLOAD_CACHE[key] = (generation, value)
    return value


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def _send(self, status: int, body: bytes, content_type: str):
        # 浏览器弃掉旧请求时写回必然 WinError 10054；那是没人收结果，不是错误。
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            self.close_connection = True

    def _json(self, data, status: int = 200):
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length).decode("utf-8")) if length else {}

    def do_GET(self):
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        # 页面打不开时，第一条要分清的事是"请求有没有到服务端"。把每一行都写进日志，
        # 这样"黑屏"可以靠一次刷新在日志里出现/不出现来定性，而不是靠猜浏览器。
        if parsed.path not in ("/api/atlas", "/api/thumb"):
            ua = (self.headers.get("User-Agent") or "")[:120]
            # 标出"真人浏览器"和"无头测试"：排查时最需要区分这两种请求。
            kind = "HEADLESS" if "Headless" in ua else ("EDGE" if "Edg/" in ua else "OTHER")
            print(f"{time.strftime('%H:%M:%S')} {kind} GET {self.path} ua={ua}", file=sys.stderr, flush=True)
        try:
            if parsed.path == "/plain":
                # 排查用：最小页面。它能看到而主页看不到，就说明浏览器没问题，是主页这边的事。
                self._send(200, (
                    "<!doctype html><meta charset='utf-8'><title>plain</title>"
                    "<body style='margin:0;background:#123;color:#fff;font:24px monospace'>"
                    "<div style='padding:24px;background:#c33'>PLAIN OK · 这个红块说明 HTML 渲染正常"
                    "<div id='t' style='margin-top:10px;font-size:16px'>脚本…</div></div>"
                    "<script>document.getElementById('t').textContent='脚本也跑了 · '+innerWidth+'x'+innerHeight+' dpr '+devicePixelRatio;</script>"
                ).encode("utf-8"), "text/html; charset=utf-8")
            elif parsed.path.startswith("/v/"):
                # 排查用：同一份文档，按名字关掉一段。用于把"整页黑"缩到某一步。
                skip = {part for part in parsed.path[3:].split(",") if part}
                html = (DEPLOY / "collision_tuner.html").read_text(encoding="utf-8")
                if "gl" in skip:
                    html = re.sub(r"gl = \$\(\"gl\"\)\.getContext\([^;]*;",
                                  "gl = null;   /* bisect: WebGL 关掉 */", html)
                if "select" in skip:
                    html = html.replace("if (first) await select(first.name);", "/* bisect: 不选默认方块 */")
                if "mesh" in skip:
                    html = html.replace("    buildGeometry();", "    /* bisect: 不上传几何 */")
                self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            elif parsed.path in ("/", "/index.html", "/raw"):
                html = (DEPLOY / "collision_tuner.html").read_text(encoding="utf-8")
                if parsed.path == "/raw":
                    # 排查用：同一份文档去掉脚本。能画出来就是脚本/画布的问题，画不出来就是样式或结构。
                    html = re.sub(r"<script[\s\S]*?</script>", "", html)
                self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            elif parsed.path == "/api/blocks":
                self._json(blocks_payload())
            elif parsed.path == "/api/block":
                name = (qs.get("name") or [""])[0]
                state = (qs.get("state") or [None])[0]
                self._json(cached(("block", name, state),
                                  lambda: block_payload(name, state)))
            elif parsed.path == "/api/view":
                name = (qs.get("name") or [""])[0]
                key = (qs.get("view") or ["front"])[0]
                if key not in VIEWS:
                    self._json({"error": f"view must be one of {VIEW_ORDER}"}, 400)
                    return
                px = int((qs.get("px") or [str(VIEW_PX)])[0])
                artifact = load_artifact(name)
                cells, _problems = resolve(artifact, name, load_overrides(paths.OVERRIDES))
                self._send(200, view_png(artifact, cells, key, px), "image/png")
            elif parsed.path == "/api/java":
                self._json(java_payload((qs.get("name") or [""])[0]))
            elif parsed.path == "/api/uv":
                try:
                    threshold = float((qs.get("threshold") or ["0.2"])[0])
                except ValueError:
                    threshold = 0.2
                name = (qs.get("name") or [""])[0]
                self._json(cached(("uv", name, threshold),
                                  lambda: uv_payload(name, threshold)))
            elif parsed.path == "/api/jobs":
                self._json(jobs_payload())
            elif parsed.path == "/api/thumb":
                item = (qs.get("id") or [""])[0]
                data = thumb_png(item)
                if data is None:
                    self._send(404, b"", "image/png")
                else:
                    self._send(200, data, "image/png")
            elif parsed.path == "/api/mesh":
                name = (qs.get("name") or [""])[0]
                state = (qs.get("state") or [""])[0] or None
                assemble = (qs.get("assemble") or [""])[0] in ("1", "true")
                options = {key[4:]: values[0] for key, values in qs.items() if key.startswith("opt.")}
                payload = cached(("mesh", name, state, assemble, tuple(sorted(options.items()))),
                                 lambda: mesh_payload(name, state, assemble, options))
                if payload.get("error"):
                    self._json(payload, 404)
                else:
                    self._json(payload)
            elif parsed.path == "/api/atlas":
                name = (qs.get("name") or [""])[0]
                data = atlas_png_for(name, (qs.get("state") or [""])[0] or None)
                if data is None:
                    self._send(404, b"", "image/png")
                else:
                    self._send(200, data, "image/png")
            else:
                self._json({"error": "not found"}, 404)
        except FileNotFoundError as error:
            self._json({"error": str(error)}, 404)
        except Exception as error:
            self._json({"error": f"{type(error).__name__}: {error}"}, 500)

    def do_POST(self):
        parsed = urlparse(self.path)
        try:
            payload = self._body()
            if parsed.path == "/api/solve":
                if payload.get("block"):
                    result = start_solve_block(payload["block"], int(payload.get("res") or 16),
                                               payload.get("mode") or DEFAULT_MODE)
                else:
                    result = start_solve(payload["source"], payload.get("name") or Path(payload["source"]).stem,
                                         int(payload.get("res") or 16), payload.get("mode") or DEFAULT_MODE)
            elif parsed.path == "/api/cell":
                result = save_cell(payload["block"], payload["cell"], payload["boxes"],
                                   payload.get("note"), payload.get("state"))
            elif parsed.path == "/api/reset":
                result = reset_cell(payload["block"], payload.get("cell"), payload.get("state"))
            else:
                self._json({"error": "not found"}, 404)
                return
            self._json(result, 400 if result.get("error") else 200)
        except KeyError as error:
            self._json({"error": f"missing field {error}"}, 400)
        except Exception as error:
            self._json({"error": f"{type(error).__name__}: {error}"}, 500)


def prewarm() -> None:
    """后台把列表与每个状态的盒子/网格算进缓存：点第一个方块时不该再等 8 秒。"""
    try:
        listing = blocks_payload()
    except Exception as error:  # noqa: BLE001 - 预热失败只能拖慢，不该让服务起不来
        print(f"prewarm list failed: {error}", file=sys.stderr)
        return
    names = [row["name"] for row in listing.get("blocks") or [] if row.get("kind") == "block"]
    queue = []
    for name in names:
        row = next(r for r in listing["blocks"] if r["name"] == name)
        # 首屏默认态（state=None）与列表里的每个状态都要预热：key 里 None 是一个独立条目。
        queue.append((name, None))
        for state in (row.get("states") or []):
            queue.append((name, state))
    from concurrent.futures import ThreadPoolExecutor
    def warm_once(pair):
        name, state = pair
        try:
            cached(("block", name, state), lambda: block_payload(name, state))
            cached(("mesh", name, state, False), lambda: mesh_payload(name, state, False))
        except Exception:  # noqa: BLE001 - 单块失败不影响其余
            pass
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(warm_once, queue))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    print(f"Collision tuner: {len(artifact_names())} artifact(s) in {artifacts.ARTIFACTS}")
    print(f"Overrides: {paths.OVERRIDES}")
    print(f"http://{args.host}:{args.port}")
    try:
        server = ThreadingHTTPServer((args.host, args.port), Handler)
    except OSError as error:
        # 端口被占多半是上一次的实例还活着（关掉启动它的 shell 不会杀掉 python 子进程），
        # 这时静默退出比让人对着一个连不上的地址排查要好。
        print(f"cannot listen on {args.host}:{args.port}: {error}", file=sys.stderr)
        return 1
    # 列表是首屏的第一请求，先同步算好（约 9 s 启动成本），再让预热去填每个状态的盒子。
    started = time.time()
    blocks_payload()
    print(f"list ready in {time.time() - started:.1f}s")
    threading.Thread(target=prewarm, name="prewarm", daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())








