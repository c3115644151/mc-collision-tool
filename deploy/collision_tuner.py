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
ARTIFACTS = ROOT / "build" / "collision"
INDEX = ROOT / "build" / "index" / "blocks.json"

sys.path.insert(0, str(DEPLOY))
from engine.project import collision_overrides, model_sources  # noqa: E402

SOURCES = model_sources()
OVERRIDES = collision_overrides()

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
from block_index import shipped_shapes  # noqa: E402
from game_shapes import normalise_state  # noqa: E402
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


def artifact_path(name: str) -> Path:
    return ARTIFACTS / f"{name}.json"


def artifact_names() -> list[str]:
    if not ARTIFACTS.is_dir():
        return []
    return sorted(path.stem for path in ARTIFACTS.glob("*.json"))


def load_artifact(name: str) -> dict:
    path = artifact_path(name)
    if not path.is_file():
        raise FileNotFoundError(f"{name}: no artifact at {path}")
    return json.loads(path.read_text(encoding="utf-8"))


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
    token = f"{int(artifact_path(name).stat().st_mtime)}-{int(OVERRIDES.stat().st_mtime) if OVERRIDES.is_file() else 0}"
    return [{"key": key, "label": VIEWS[key][0],
             "url": f"/api/view?name={quote(name)}&view={key}&v={token}"} for key in VIEW_ORDER]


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


def _quirks(name: str) -> dict:
    """The special cases this model needs, or nothing. Never fatal: a report, not a verdict."""
    try:
        return block_mesh.model_quirks(name)
    except Exception as error:
        return {"error": str(error)}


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
    entry = state_entry(load_overrides(OVERRIDES).get(block) or {}, state)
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



# Properties that split one piece across two block positions, and where each value sits.
# vanilla calls them half/part; a mod may add its own, and the rule is only used when the property
# exists and both values are known.
STACK_LEVELS = {"lower": 0, "bottom": 0, "base": 0, "single": 0,
                "upper": 1, "top": 1}


CELL_AXES = (("layer", "l"), ("column", "c"), ("row", "r"))


def _state_string(props: dict) -> str:
    return ",".join(f"{name}={props[name]}" for name in sorted(props))


def drawn_cells(name: str, state: str | None, cells: dict) -> dict[str, bool]:
    """Which cells the model actually draws something in.

    A multiblock renders the model from its anchor; the other cells carry collision but show
    nothing. Listing them as ordinary cells invites editing a box nobody can see, so the studio
    needs the difference spelled out.
    """
    offsets = cell_offsets(name, state, cells)
    quads = build_block_mesh(name, without_cell_props(state) if state else state, True,
                             anchor_triple(name)).get("quads") or []
    matrix = _variant_rotation(name, state)
    boxes: dict[str, list[float]] = {}
    for key in cells:
        ox, oy, oz = offsets[key]
        boxes[key] = [ox, oy, oz, ox + 16, oy + 16, oz + 16]
    drawn: dict[str, bool] = {}
    for key, box in boxes.items():
        hit = False
        for quad in quads:
            lo = [min(p[axis] for p in quad["pos"]) for axis in range(3)]
            hi = [max(p[axis] for p in quad["pos"]) for axis in range(3)]
            if all(lo[axis] <= box[axis + 3] and hi[axis] >= box[axis] for axis in range(3)):
                hit = True
                break
        drawn[key] = hit
    return drawn


def cell_offsets(name: str, state: str | None, cells: dict) -> dict[str, list[int]]:
    """Every cell's world offset, in the state's own frame.

    The game measures a cell from the anchor and then turns it with the facing
    (DecorativeStructureBlock.rotateOffset): south is (-dx, -dz), east is (-dz, dx). Computing the
    offset without that turn leaves the boxes of a turned piece half a block off the model, which
    is exactly what the close-up audit reported (turned state gap 6).
    """
    anchor = anchor_triple(name)
    matrix = _variant_rotation(name, state)
    out: dict[str, list[int]] = {}
    for key in cells:
        layer, column, row = (int(v) for v in key.split(","))
        offset = [(column - anchor[1]) * 16, (layer - anchor[0]) * 16, (row - anchor[2]) * 16]
        if matrix is not None:
            turned = block_mesh.apply_matrix([list(r) for r in matrix], [float(v) for v in offset],
                                             [0.0, 0.0, 0.0])
            offset = [int(round(v)) for v in turned]
        out[key] = offset
    return out


@functools.lru_cache(maxsize=None)
def declared_anchor(name: str) -> tuple[int, int, int]:
    """Which cell the piece hangs from, read off the blockstate when Java never declared it.

    A multi-cell piece draws its model only in its anchor cell (px=1): the other cells apply a
    placeholder. Measuring offsets from a zero anchor puts every box half a piece away from the model —
    the boxes look like they belong to the neighbour block.
    """
    data = block_mesh.blockstate(name)
    best = None
    best_extent = 0.0
    for props, value in data.get("variants") or []:
        entries = [(props, value)]
        best, best_extent = _anchor_candidate(name, entries, best, best_extent)
    for props, apply in data.get("multipart") or []:
        entries = [(props, item) for item in (apply if isinstance(apply, list) else [apply])
                   if isinstance(item, dict)]
        best, best_extent = _anchor_candidate(name, entries, best, best_extent)
    return best or (0, 0, 0)


def _anchor_candidate(name: str, entries, best, best_extent):
    for props, value in entries:
        # 只有 px/py 这种"以中间格为基准"的件才需要推导锚点（多格件只在中格画整件）。
        # layer/column/row 的网格件是从第 0 格铺开的，锚点就是 (0,0,0)，推导反而会整体偏一格。
        if "px" not in props and "py" not in props:
            continue
        model = (value or {}).get("model") if isinstance(value, dict) else None
        if not model:
            continue
        elements = block_mesh.load_model(model).get("elements") or []
        if not elements:
            continue
        extent = max(max(float(e["to"][axis]) for e in elements)
                     - min(float(e["from"][axis]) for e in elements) for axis in range(3))
        if extent <= best_extent:
            continue
        layer = props.get("layer", props.get("py", props.get("half", 0)))
        column = props.get("column", props.get("px", 0))
        row = props.get("row", 0)
        try:
            best = (int(float(layer)), int(float(column)), int(float(row)))
        except (TypeError, ValueError):
            continue
        best_extent = extent
    return best, best_extent


def anchor_triple(name: str) -> tuple[int, int, int]:
    """The cell the piece hangs from (layer, column, row); every offset is measured from it."""
    entry = shipped_shapes().get(name) or {}
    anchor = entry.get("anchor")
    if anchor:
        return tuple(int(v) for v in anchor)
    return declared_anchor(name)


def cell_offset_of(key: str, anchor: tuple[int, int, int] = (0, 0, 0)) -> list[int]:
    layer, column, row = (int(part) for part in key.split(","))
    # 游戏里格位移是"属性值减锚点"：床的锚点 column=0,row=1，用 row*16 会让每一格都朝床尾挪一格。
    return [(column - anchor[1]) * 16, (layer - anchor[0]) * 16, (row - anchor[2]) * 16]


def _cell_key(props: dict) -> str:
    """Which block position a state names: layer/column/row, or half/part for stacked pieces."""
    level = props.get("layer")
    if level is None:
        for prop, value in props.items():
            if prop in ("half", "part") and value in STACK_LEVELS:
                level = STACK_LEVELS[value]
                break
    column = props.get("column") or 0
    row = props.get("row") or 0
    try:
        return f"{int(float(level))},{int(float(column))},{int(float(row))}"
    except (TypeError, ValueError):
        return "0,0,0"


# 多格方块的格偏移跟着朝向转，规则由方块自己定（ArchBlock.rotateOffset：dx=槽位，dz=深度）。
# 键仍是 "层,列,行"（level→y、column→x、row→z），但列/行由旋转后的世界偏移反推，
# 这样页面按 cellOrigin 抬盒子时，抬的就是游戏里那一格的位置。
FACING_OFFSETS = {
    "north": lambda dx, dz: (dx, dz),
    "south": lambda dx, dz: (-dx, -dz),
    "east": lambda dx, dz: (-dz, dx),
    "west": lambda dx, dz: (dz, -dx),
}


def facing_cell(props: dict) -> tuple[str, list[int]] | None:
    """A state that names its own block position through px/py: key and block-pixel offset."""
    if "px" not in props or "py" not in props:
        return None
    try:
        px = int(float(props["px"]))
        py = int(float(props["py"]))
    except (TypeError, ValueError):
        return None
    rotate = FACING_OFFSETS.get(str(props.get("facing", "north")), FACING_OFFSETS["north"])
    dx, dz = rotate(px - 1, 0)
    offset = [dx * 16, py * 16, dz * 16]
    key = f"{py},{dx},{dz}"
    return key, offset


CELL_AXIS = {"layer": 1, "half": 1, "part": 1, "py": 1, "column": 0, "px": 0, "row": 2}


def _variant_rotation(name: str, state) -> list | None:
    """The blockstate rotation for the state on show (x/y degrees), as FaceBakery applies it."""
    if not state or "=" not in str(state):
        return None
    data = block_mesh.blockstate(name)
    wanted = variant_props(state)
    for props, value in data.get("variants") or []:
        if all(props.get(key, "") == wanted.get(key, "") for key in wanted):
            return block_mesh.variant_matrix(float(value.get("x", 0) or 0), float(value.get("y", 0) or 0))
    # multipart 件（床）的旋转写在条件里：{"facing":"west"} -> {"model":..., "y": 270}
    for props, value in data.get("multipart") or []:
        if not all(props.get(key) == wanted.get(key) for key in props if key in wanted):
            continue
        entries = value if isinstance(value, list) else [value]
        for entry in entries:
            if isinstance(entry, dict) and ("x" in entry or "y" in entry):
                return block_mesh.variant_matrix(float(entry.get("x", 0) or 0),
                                                 float(entry.get("y", 0) or 0))
    return None


def bbox_for(name: str, state) -> list[float] | None:
    """model_bbox with the state's own variant rotation folded in."""
    rotation = _variant_rotation(name, state)
    key = tuple(tuple(row) for row in rotation) if rotation else None
    return model_bbox(name, key)


@functools.lru_cache(maxsize=None)
def model_bbox(name: str, rotation: tuple | None = None) -> list[float] | None:
    """The piece model's own corner box in block pixels, root transform and variant rotation included.

    The grid the cells sit on has to be the grid the model is drawn on: a turned piece is the same
    geometry turned a quarter turn, so its model box is turned too. Anchoring the cells on the
    unrotated box put every non-default facing's boxes beside the model.
    """
    models = block_mesh.state_models(name)
    if not models:
        return None
    model = block_mesh.load_model(models[0])
    elements = model.get("elements") or []
    if not elements:
        return None
    corners = []
    shift = model.get("transform") or {}
    move = shift.get("translation") or [0, 0, 0] if isinstance(shift, dict) else [0, 0, 0]
    for e in elements:
        lo = [float(e["from"][axis]) + float(move[axis]) * 16.0 for axis in range(3)]
        hi = [float(e["to"][axis]) + float(move[axis]) * 16.0 for axis in range(3)]
        for bits in range(8):
            corners.append([lo[0] if not bits & 1 else hi[0],
                            lo[1] if not bits & 2 else hi[1],
                            lo[2] if not bits & 4 else hi[2]])
    if rotation is not None:
        matrix = [list(row) for row in rotation]
        corners = [block_mesh.apply_matrix(matrix, point, block_mesh.CELL_CENTER) for point in corners]
    low = [min(point[axis] for point in corners) for axis in range(3)]
    high = [max(point[axis] for point in corners) for axis in range(3)]
    return [low[0], low[1], low[2], high[0], high[1], high[2]]


@functools.lru_cache(maxsize=None)
def property_ranges(name: str) -> dict[str, tuple[int, int]]:
    """Each cell property's real value range, read off the shapes the game reports."""
    entry = shipped_shapes().get(name) or {}
    ranges: dict[str, tuple[int, int]] = {}
    for key in (entry.get("variants") or {}):
        for part in key.split(","):
            prop, _, raw = part.partition("=")
            if prop not in CELL_AXIS:
                continue
            try:
                value = int(float(raw))
            except ValueError:
                continue
            low, high = ranges.get(prop, (value, value))
            ranges[prop] = (min(low, value), max(high, value))
    return ranges


def grid_offset(props: dict, ranges: dict, bbox, matrix=None,
                anchor: tuple[int, int, int] = (0, 0, 0)) -> list[int]:
    """Where a cell sits, measured from the anchor cell the way the game measures it.

    The block's own keys say which cell a state is (layer/column/row, px/py); the game turns that
    into an offset with property - anchor (DecorativeStructureBlock.rotateOffset). Guessing the
    grid from the model's corner box put a piece's boxes one row towards the foot.
    """
    offset = [0, 0, 0]
    for prop, axis in CELL_AXIS.items():
        if prop not in props or prop not in ranges:
            continue
        try:
            value = int(float(props[prop]))
        except (TypeError, ValueError):
            continue
        anchor_value = anchor[{"layer": 0, "column": 1, "row": 2}.get(prop, 0)]
        offset[axis] = (value - anchor_value) * 16
    if matrix is not None:
        # 格子之间的位移也要跟着变体转：朝西的床，行是沿 x 铺开的。
        turned = block_mesh.apply_matrix([list(row) for row in matrix], [float(v) for v in offset], [0.0, 0.0, 0.0])
        offset = [int(round(v)) for v in turned]
    return offset


@functools.lru_cache(maxsize=None)
def model_span(name: str) -> tuple[float, float, float] | None:
    """The piece model's own extent in block pixels: how many blocks it really covers."""
    models = block_mesh.state_models(name)
    if not models:
        return None
    model = block_mesh.load_model(models[0])
    elements = model.get("elements") or []
    if not elements:
        return None
    low = [min(float(e["from"][axis]) for e in elements) for axis in range(3)]
    high = [max(float(e["to"][axis]) for e in elements) for axis in range(3)]
    return tuple(high[axis] - low[axis] for axis in range(3))


def _cells_from_shape_table(name: str, state: str | None) -> dict[str, list] | None:
    """Multipart pieces keep their cell structure in the Java shape table, not in the blockstate.

    A multi-block piece is one model per facing with many shapes keyed column/layer/row; its blockstate has four
    entries and no cell properties at all. Reading cells off the blockstate therefore produced one
    cell and one cell lost its hitbox. The shape table is the authority here: group the variant
    keys by their cell properties and keep the ones that match the state on show.
    """
    entry = shipped_shapes().get(name) or {}
    variants = entry.get("variants") or {}
    if not variants:
        return None
    # "默认" 不是状态：variant_props 会把标签本身当成一个属性，过滤后什么都不剩。
    current = variant_props(state) if state and "=" in str(state) else {}
    cell_props = {"layer", "column", "row", "px", "py", "half", "part"}
    # 状态没写全的属性（床的 occupied）不能"全都要"——那会把坐人/空床两套形状叠起来。
    # 按形状表顺序取第一条匹配项的取值，把它钉死。
    nailing = {}
    for key in variants:
        props = variant_props(key)
        if any(props.get(p) != v for p, v in current.items() if p not in cell_props):
            continue
        for prop, value in props.items():
            if prop not in cell_props and prop not in current:
                nailing.setdefault(prop, value)
        break
    current = dict(current, **nailing)
    bbox = model_bbox(name)
    matrix = _variant_rotation(name, state)
    ranges = property_ranges(name)
    cells: dict[str, list] = {}
    for key, boxes in variants.items():
        props = variant_props(key)
        if any(props.get(p) != v for p, v in current.items() if p not in cell_props):
            continue
        if not boxes:
            continue
        keys = {prop: props[prop] for prop in CELL_AXIS if prop in props}
        if keys:
            cell = "%s,%s,%s" % (keys.get("layer", 0), keys.get("column", 0), keys.get("row", 0))
        else:
            offset = grid_offset(props, ranges, bbox, matrix, anchor_triple(name))
            cell = f"{offset[1] // 16},{offset[0] // 16},{offset[2] // 16}"
        cells[cell] = [list(box) for box in boxes]
    return cells if len(cells) > 1 else None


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
    base, problems = resolve(artifact, name, {})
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


CELL_PROP_NAMES = ("layer", "column", "row", "px", "py")


def without_cell_props(state: str | None) -> str | None:
    """Drop the props that say which cell a state is in, keep the ones that say how it looks.

    "整件" has to draw every cell, so asking for one cell's state and then assembling gives one
    cell (that was the "27 个格子部件，实为 0" bug). The orientation props stay: a multi-cell piece facing
    east is still the whole piece turned a quarter turn.
    """
    if not state:
        return state
    kept = []
    for part in state.split(","):
        key, _, value = part.partition("=")
        if key in CELL_PROP_NAMES:
            continue
        kept.append(part)
    return ",".join(kept) or None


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


def blockstate_stamp(name: str) -> float:
    path = project_paths.assets_root() / "blockstates" / f"{name.split(':')[-1]}.json"
    return path.stat().st_mtime if path.is_file() else 0.0


def atlas_png_for(name: str, state: str | None = None) -> bytes | None:
    data = atlas_png_for_block(name, state)
    if data is not None:
        return data
    entry = index_blocks().get(name) or {}
    picked = solvable_model(entry) if entry else None
    if not picked:
        return None
    return atlas_png(picked[0])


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


def block_spec(name: str) -> dict | None:
    """The project's own names for this block's variants, or None to use the generic wording."""
    return variant_labels.spec_for(ROOT, name)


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


DIRECTIONS = {"north": "朝北", "east": "朝东", "south": "朝南", "west": "朝西",
              "up": "朝上", "down": "朝下"}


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


def unsynced_cells(name: str) -> int:
    """How many of this block's cells a saved override moves away from the game's own shape.

    Zero when nothing was tuned, when the game has no reading (unknown is not different), or when
    the tuned cells already match — the same rule the inspector chip and collision-diff use.
    """
    entry = load_overrides(OVERRIDES).get(name) or {}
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


def blocks_payload() -> dict:
    overrides = load_overrides(OVERRIDES)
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
    return {"blocks": rows, "sources": [str(p.relative_to(SOURCES)) for p in sorted(SOURCES.rglob("*.bbmodel"))],
            "stats": {"withArtifact": sum(1 for r in rows if r.get("status") == "artifact"),
                      "blocks": sum(1 for r in rows if r.get("kind") == "block"),
                      "solvable": sum(1 for r in rows if r.get("kind") == "block" and r.get("solvable")),
                      "sources": sum(1 for r in rows if r.get("kind") == "source")}}


def write_overrides(overrides: dict) -> Path:
    OVERRIDES.parent.mkdir(parents=True, exist_ok=True)
    OVERRIDES.write_text(json.dumps(overrides, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                         encoding="utf-8", newline="\n")
    return OVERRIDES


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
    overrides = load_overrides(OVERRIDES)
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
    return {"saved": str(OVERRIDES), "block": block, "cell": cell, "state": state}


def reset_cell(block: str, cell: str | None, state: str | None = None) -> dict:
    overrides = load_overrides(OVERRIDES)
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
    model = (SOURCES / source).resolve()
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
                cells, _problems = resolve(artifact, name, load_overrides(OVERRIDES))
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
    print(f"Collision tuner: {len(artifact_names())} artifact(s) in {ARTIFACTS}")
    print(f"Overrides: {OVERRIDES}")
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








