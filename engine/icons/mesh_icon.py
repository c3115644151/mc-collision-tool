#!/usr/bin/env python3
"""A 16-bit-friendly GUI icon for a block whose model is not a plain JSON cuboid model.

The icon pipeline renders the fitted proxy JSON that lives in models/item_icons/. An OBJ piece
(an OBJ piece) has no proxy, so the list showed an empty slot. This module rasterises the same
mesh the 3D viewport uses, through the game's GUI camera, and reuses the sheet's pixel z-buffer --
so the icon and the viewport cannot disagree about the model.
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import mesh as block_mesh  # noqa: E402
from engine.icons.item_icon_preview import _render_projected_depth_buffer, gui_screen_point  # noqa: E402

GUI_SCALE = (0.625, 0.625, 0.625)
GUI_ROTATION = (30.0, 225.0, 0.0)


def render_mesh_icon(block_id: str, size: int = 64, state: str | None = None) -> bytes | None:
    mesh = block_mesh.build_block_mesh(block_id, state)
    if not mesh.get("quads"):
        return None
    atlas = block_mesh.atlas_image_for_block(block_id, state)
    if atlas is None:
        return None
    aw, ah = atlas.size
    size = max(16, min(128, int(size)))

    # 先把每个面的四个角投到 GUI 屏幕空间，再按屏幕包围盒取景：模型在块坐标里的中心不等于屏幕中心，
    # 直接按块坐标居中会让图标缩到角落（OBJ 件就是这么只占了右下角一块）。
    raw = []
    for quad in mesh["quads"]:
        projected, depths = [], []
        for point in quad["pos"]:
            screen, depth = gui_screen_point(point, GUI_ROTATION)
            projected.append((screen[0] * GUI_SCALE[0], screen[1] * GUI_SCALE[1]))
            depths.append(depth * GUI_SCALE[2])
        raw.append((projected, depths, quad))

    xs = [p[0] for projected, _, _ in raw for p in projected]
    ys = [p[1] for projected, _, _ in raw for p in projected]
    cx, cy = (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0
    span = max(max(xs) - min(xs), max(ys) - min(ys), 1e-6)
    ppm = size * 0.9 / span

    prepared = []
    for projected, depths, quad in raw:
        centered = [(x - cx, y - cy) for x, y in projected]
        uv_points = [(u * aw, v * ah) for u, v in quad["uv"]]
        prepared.append((sum(depths) / 4.0, "up", centered, atlas, uv_points, depths, 0,
                         quad["shade"]))
    image = _render_projected_depth_buffer(prepared, size, {}, "isometric", ppm, (0.0, 0.0))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("usage: mesh_icon.py <block-id> [size]")
    target = sys.argv[1]
    data = render_mesh_icon(target, int(sys.argv[2]) if len(sys.argv) > 2 else 64)
    print("bytes", len(data or b""))
    if data:
        Path(f"build/shots/mesh_icon_{target}.png").write_bytes(data)