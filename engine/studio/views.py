"""Views of one collision artifact: three orthogonal projections and their URLs."""
from __future__ import annotations

import io
import math
from pathlib import Path

from urllib.parse import quote

from PIL import Image, ImageDraw

from engine.collision.parse_model import load_cubes
from engine.collision.visualize import aabb
from engine.studio import paths
from engine.studio.artifacts import artifact_path
from engine.studio.cells import anchor_triple, cell_offset_of
from engine.collision.parse_model import cube_aabb
from engine.studio.cache import cached
_CUBES: dict[str, tuple[float, list]] = {}

VIEWS = {
    "front": ("前视图（从南看）", 0, False, 1, False, 2),
    "side": ("侧视图（从东看）", 2, True, 1, False, 0),
    "top": ("俯视图（从上看）", 0, False, 2, True, 1),
}
VIEW_ORDER = ("front", "side", "top")
VIEW_PX = 512  # 面板宽约 400 px：画小了会被浏览器放大成马赛克
GRID_STEP = 16.0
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
def parsed_cell(cell: str) -> tuple[int, int, int]:
    parts = [int(v) for v in cell.split(",")]
    if len(parts) != 3:
        raise ValueError(f"cell {cell!r}: expected gx,gy,gz")
    return parts[0], parts[1], parts[2]
