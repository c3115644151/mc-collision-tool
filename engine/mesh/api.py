"""api layer of the mesh engine (see ARCHITECTURE.md)."""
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

from engine.mesh.constants import CELL_CENTER
from engine.mesh.files import load_model, resolve_ref
from engine.mesh.atlas import atlas_for_refs, element_refs
from engine.mesh.geometry import apply_matrix, apply_root, order_two_sided, quads_for, root_transform, variant_matrix
from engine.mesh.states import blockstate_parts
from engine.mesh.quirks import obj_quads, plugin_mesh
def build_mesh(model_id: str) -> dict:
    """One model file: the fallback when a block has no blockstate to assemble."""
    model = load_model(model_id)
    if model.get("loader"):
        return {"model": model_id, "quads": [], "obj": True, "loader": model["loader"],
                "atlas": None, "rects": {}, "atlasSize": (0, 0)}
    refs = element_refs(model.get("elements") or [], model.get("textures") or {})
    atlas, rects, atlas_size = atlas_for_refs(refs)
    quads = quads_for(model.get("elements") or [], model.get("textures") or {}, rects, atlas_size)
    quads, two_sided = order_two_sided(quads)
    return {"model": model_id, "quads": quads, "atlas": atlas, "rects": rects,
            "atlasSize": atlas_size, "obj": False, "twoSided": two_sided}
def cell_offset(model_id: str) -> tuple[float, float, float]:
    """Where a per-cell model sits inside the assembled piece, read off its own name; None when absolute.

    Multi-cell blockstates name one model per cell: piece_l1_c2 is layer 1 (up y), column 2 (along
    x); piece_l0_c0_r1 is row 1 (along z) of a 3x3 board. A model without a cell suffix is
    the whole piece authored in absolute coordinates (a wide piece can be 3 blocks across), and moving
    it by a guessed cell tears it apart -- so that case returns None instead of (0, 0, 0).
    """
    name = model_id.split(":")[-1].split("/")[-1]
    if not re.search(r"_[lcr]\d+", name):
        return None      # 没有格子后缀 = 整件模型（绝对坐标），不能按格子平移
    layer = re.search(r"_l(\d+)", name)
    column = re.search(r"_c(\d+)", name)
    row = re.search(r"_r(\d+)", name)
    # DecorativeStructureBlock 的约定（tools/collision/multiblock.py:175 cell_property_map）：
    # LAYER 是竖直轴（y）、COLUMN 是 x、ROW 是 z。把 row 也算到 y 上，三层格子就会叠成一团。
    # 预览用的格子坐标：x=column、y=layer、z=row 各乘一格。它和页面抬碰撞盒的 cellOrigin 必须同一套，
    # 否则网格与红盒会错开一格；世界里的锚点偏移由方块本身负责，不在这里补。
    x = float(int(column.group(1)) * 16) if column else 0.0
    y = float(int(layer.group(1)) * 16) if layer else 0.0
    z = float(int(row.group(1)) * 16) if row else 0.0
    return (x, y, z)
def build_block_mesh(block_id: str, state: str | None = None, assemble: bool = False,
                     anchor: tuple[int, int, int] = (0, 0, 0),
                     options: dict | None = None) -> dict:
    """One state's geometry, as the game draws it.

    assemble=True is the studio's own view: it drops the cell properties from the state, picks the
    part for each cell and lays them out at their cell offsets, so a multi-cell piece reads as one object
    instead of one sixth of it. That layout is *not* what the game draws for a state -- the parity
    gate compares against the game, so the default has to be the per-state truth.
    """
    if options is None:
        options = {}
    plugged = plugin_mesh(block_id, state, options)
    if plugged is not None:
        plugged["partsSource"] = True
        return plugged

    parts = blockstate_parts(block_id, state, cells=not assemble)
    if not parts:
        single = build_mesh(block_id)
        single["parts"] = 0
        return single
    loaded = []
    for model_id, x_deg, y_deg, _layer in parts:
        model = load_model(model_id)
        if model.get("missing"):
            continue
        loaded.append((model_id, model, x_deg, y_deg))
    refs: list[str] = []
    for model_id, model, _x, _y in loaded:
        for ref in element_refs(model.get("elements") or [], model.get("textures") or {}):
            if ref not in refs:
                refs.append(ref)
        if model.get("loader"):
            for value in (model.get("textures") or {}).values():
                resolved = resolve_ref(model.get("textures") or {}, value) if isinstance(value, str) else None
                if resolved and resolved not in refs:
                    refs.append(resolved)
    atlas, rects, atlas_size = atlas_for_refs(refs)
    quads: list[dict] = []
    for model_id, model, x_deg, y_deg in loaded:
        elements = model.get("elements") or []
        matrix = variant_matrix(x_deg, y_deg)
        offset = cell_offset(model_id) or (0.0, 0.0, 0.0)
        if assemble and any(anchor):
            # 格偏移以锚点为基准（DecorativeStructureBlock 的 anchor）：告示板板的锚点是中间格，
            # 不减去它，模型整体比碰撞箱偏一格。
            offset = (offset[0] - anchor[1] * 16, offset[1] - anchor[0] * 16, offset[2] - anchor[2] * 16)
        if model.get("loader"):
            produced = obj_quads(model, rects, atlas_size)
            # OBJ 也要吃变体旋转与根变换：OBJ 件的块状态同样带 y 旋转，跳过这两步会让整台
            # 模型停在"没有朝向"的位置上。
            root = root_transform(model)
            if matrix or root:
                for quad in produced:
                    points = quad["pos"]
                    if root:
                        points = [apply_root(point, root) for point in points]
                    if matrix:
                        points = [apply_matrix(matrix, point, CELL_CENTER) for point in points]
                    quad["pos"] = points
            movable = False
        else:
            # 有没有格子后缀决定它是不是“一件里的某格”：名字带后缀的按格平移；整件绝对坐标的不动。
            # 不能用 bbox 判断——告示板板的檐口本来就故意伸出自己那一格（z -1.7..17.7）。
            movable = assemble and cell_offset(model_id) is not None
            # 每格部件绕自己那一格的中心转（游戏里就是这样：每个方块各自转自己的模型），
            # 格与格之间的位置由下面的 offset 负责；offset 已经按变体转好了。
            produced = quads_for(elements, model.get("textures") or {}, rects, atlas_size, matrix,
                                 root_transform(model), origin=CELL_CENTER)
        if movable and matrix and any(offset):
            # 整件在转，格子也在转：位移要绕整件原点转一次，部件本身也必须绕同一个原点转。
            # 各转各的（部件绕自己那格的中心）等于给每格加了一次不同方向的平移——
            # 告示板板朝东时部件就是那样散开的。
            offset = tuple(apply_matrix([list(row) for row in matrix], [float(v) for v in offset],
                                        (0.0, 0.0, 0.0)))
        for quad in produced:
            # quads_for 已经把 matrix 应用过了；这里再应用一次等于把朝向转两遍（90° 变 180°，
            # 45° 变 90°）。只保留按格平移这一步。
            if movable and any(offset):
                quad["pos"] = [[point[0] + offset[0], point[1] + offset[1], point[2] + offset[2]]
                               for point in quad["pos"]]
            quads.append(quad)
    if not quads:
        single = build_mesh(block_id)
        single["parts"] = 0
        return single
    quads, two_sided = order_two_sided(quads)
    return {"model": block_id, "quads": quads, "atlas": atlas, "rects": rects,
            "atlasSize": atlas_size, "parts": len(loaded), "obj": any(
                model.get("loader") for _id, model, _x, _y in loaded),
            "twoSided": two_sided}
def atlas_png(mesh: dict) -> bytes | None:
    """The PNG bytes of a built mesh's atlas, for the browser to upload as one texture."""
    atlas = (mesh or {}).get("atlas")
    if atlas is None:
        return None
    buffer = io.BytesIO()
    atlas.save(buffer, format="PNG")
    return buffer.getvalue()
def atlas_image_for_block(block_id: str, state: str | None = None) -> Image.Image | None:
    """The assembled piece's atlas as a PIL image (mesh_icon rasterises through it)."""
    return build_block_mesh(block_id, state).get("atlas")
def atlas_png_for_block(block_id: str, state: str | None = None) -> bytes | None:
    return atlas_png(build_block_mesh(block_id, state))
def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", help="model id, e.g. namespace:block/name")
    args = parser.parse_args()
    mesh = build_mesh(args.model)
    print(f"{args.model}: {len(mesh['quads'])} quads, atlas {mesh['atlasSize']}")
    return 0
