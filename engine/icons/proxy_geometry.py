"""几何量测与屏幕位移：包围盒、指纹、.bbmodel 的 GUI 变换索引、根变换烘焙、屏幕雅可比。"""
from __future__ import annotations

import copy
import json
import math
from itertools import product
from pathlib import Path
from typing import Any

from engine.icons.gui_measure import apply_rotation, corners, project_iso
from engine.icons.proxy_constants import (GUI_FLOOR_Y, GUI_ICON_TARGET_PX, MAX_PROJECTED_ICON_PIXELS,
                                       TARGET_BLOCK_SIZE, VANILLA_BLOCK_GUI)


def gui_icon_target_px(source_longest: float) -> float:
    """Honest GUI target: full vanilla edge for >=1 block, proportional below.

    ``normalize_to_block`` inflates every model to a one-block AABB, so fitting
    every proxy to the full 15.7px edge erased the real size difference between
    a one-block piece and a half-block piece. The source model's original
    longest AABB edge is its true size class in block units: a 5-unit teacup is
    31% of a block and should read as ~31% of the vanilla icon edge. Above one
    block we cap at 1.0 so multi-block models stay at the vanilla edge instead
    of overflowing the slot.
    """
    if source_longest <= 0:
        return GUI_ICON_TARGET_PX
    ratio = min(1.0, source_longest / TARGET_BLOCK_SIZE)
    return round(GUI_ICON_TARGET_PX * ratio, 4)


def rotate_relative_to_vanilla_gui(point, rotation):
    """Apply only the item's yaw difference; the GUI camera pitch stays level."""
    rotation = rotation or VANILLA_BLOCK_GUI["rotation"]
    yaw_delta = float(rotation[1]) - float(VANILLA_BLOCK_GUI["rotation"][1])
    return apply_rotation(point, [0.0, yaw_delta, 0.0], [8.0, 8.0, 8.0])


def rotate_for_display(point, rotation):
    """Full display rotation, pitch included: the offline views must not bake 30 degrees in."""
    """Rotate a point by the difference between an authored display transform and
    the vanilla GUI camera the shared projection is built around (pitch 30, yaw 225).

    Yaw alone was not enough: a painter that only applies the yaw difference keeps
    the vanilla camera elevation, so an authored level camera (pitch 0) still drew
    the model's top faces at 30 degrees and a low camera hid nothing. Every preview
    of a firstperson/thirdperson/gui transform has to move the elevation too.
    """
    rotation = rotation or VANILLA_BLOCK_GUI["rotation"]
    pitch_delta = float(rotation[0]) - float(VANILLA_BLOCK_GUI["rotation"][0])
    yaw_delta = float(rotation[1]) - float(VANILLA_BLOCK_GUI["rotation"][1])
    return apply_rotation(point, [pitch_delta, yaw_delta, 0.0], [8.0, 8.0, 8.0])


def geometry_bounds(model: dict[str, Any]) -> tuple[float, float, float, float, float, float] | None:
    points = corners(model)
    if not points:
        return None
    return (
        min(p[0] for p in points), min(p[1] for p in points), min(p[2] for p in points),
        max(p[0] for p in points), max(p[1] for p in points), max(p[2] for p in points),
    )


def geometry_fingerprint(model: dict[str, Any]):
    """Stable element-corner fingerprint shared by exported JSON and bbmodel."""
    elements = []
    for element in model.get("elements", []):
        low, high = element.get("from"), element.get("to")
        if not low or not high:
            continue
        points = []
        for x, y, z in product((low[0], high[0]), (low[1], high[1]), (low[2], high[2])):
            point = (x, y, z)
            rotation = element.get("rotation")
            if rotation:
                point = apply_rotation(point, rotation, element.get("origin"))
            points.append(tuple(round(float(value), 3) for value in point))
        elements.append(tuple(sorted(points)))
    return tuple(sorted(elements))


def index_bbmodel_gui_transforms(source_directories: list[Path]):
    """Index only exact geometry matches; ambiguous matches are discarded."""
    candidates: dict[tuple, list[tuple[Path, dict]]] = {}
    for directory in source_directories:
        if not directory.is_dir():
            continue
        for path in directory.rglob("*.bbmodel"):
            try:
                model = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            gui = model.get("display", {}).get("gui")
            fingerprint = geometry_fingerprint(model)
            if fingerprint:
                candidates.setdefault(fingerprint, []).append((path, gui))
    return {
        fingerprint: entries[0]
        for fingerprint, entries in candidates.items()
        if len(entries) == 1 and isinstance(entries[0][1], dict)
    }


def normalize_to_block(model: dict[str, Any], target_size: float = TARGET_BLOCK_SIZE,
                       reference_bounds: tuple[float, float, float, float, float, float] | None = None):
    """Fit geometry to one block so the icon reads at the size a block item does.

    All three axes center on the block center. A model that fills the slot height
    lands exactly on the slot floor either way, but a flat icon (a rug, a flat piece
    canopy) measured 3-4 icon pixels below the slot centre while it was floored,
    which is what the entryway icon gate reported. The longest AABB side is scaled
    to 16 model units in both directions:
    a multi-block piece shrinks, a small piece grows. Vanilla block items are exactly
    one block and draw at their true size, so matching one block is what makes
    every furniture icon the same visual weight in the slot; leaving small pieces
    at authored scale is what made them unreadable. The GUI display is
    minecraft:block/block's own, so Minecraft places the icon. Face UVs and
    texture references are untouched.
    """
    if target_size <= 0:
        raise ValueError("target_size must be positive")
    source_bounds = geometry_bounds(model)
    if source_bounds is None:
        return None
    bounds = reference_bounds or source_bounds
    minimum, maximum = bounds[:3], bounds[3:]
    spans = [maximum[i] - minimum[i] for i in range(3)]
    longest = max(spans)
    if longest <= 1e-8:
        return None
    scale = target_size / longest
    center_x = (minimum[0] + maximum[0]) * 0.5
    center_y = (minimum[1] + maximum[1]) * 0.5
    center_z = (minimum[2] + maximum[2]) * 0.5

    def transform_point(point):
        return [round((point[0] - center_x) * scale + 8.0, 6),
                round((point[1] - center_y) * scale + 8.0, 6),
                round((point[2] - center_z) * scale + 8.0, 6)]

    result = copy.deepcopy(model)
    for element in result.get("elements", []):
        element["from"] = transform_point(element["from"])
        element["to"] = transform_point(element["to"])
        if "origin" in element:
            element["origin"] = transform_point(element["origin"])
        rotation = element.get("rotation")
        if isinstance(rotation, dict) and "origin" in rotation:
            rotation["origin"] = transform_point(rotation["origin"])

    gui = copy.deepcopy(VANILLA_BLOCK_GUI)
    # Vanilla's 0.625 stays fixed: the mesh is already one block, so this is the
    # same camera and scale a vanilla block item uses. slot_cap below is only a
    # safety net for a projected outline that still reaches past the slot.
    gui_scale = list(VANILLA_BLOCK_GUI["scale"])
    result["display"] = {"gui": gui}
    final_bounds = geometry_bounds(result)
    if final_bounds is None:
        return None
    projected = []
    for point in corners(result):
        view_point = rotate_relative_to_vanilla_gui(point, gui["rotation"])
        projected.append(project_iso(((view_point[0] - 8.0) * gui_scale[0],
                                      (view_point[1] - 8.0) * gui_scale[1],
                                      (view_point[2] - 8.0) * gui_scale[2])))
    projected_extent = max((abs(value) for point in projected for value in point), default=0.0)
    slot_cap = min(1.0, (MAX_PROJECTED_ICON_PIXELS * 0.5) / projected_extent) if projected_extent else 1.0
    gui_scale = [value * slot_cap for value in gui_scale]
    gui["scale"] = [round(value, 6) for value in gui_scale]
    result["display"]["gui"] = gui
    return {
        "model": result,
        "scale": scale,
        "gui_scale": gui_scale,
        "source_bounds": source_bounds,
        "normalization_bounds": bounds,
        "final_bounds": final_bounds,
        "target_size": target_size,
    }


def bake_root_transform(model):
    """Fold a translation-only root "transform" into the element coordinates.

    A NeoForge root transform is applied when the model is baked, so an item proxy
    that keeps it needs every element shifted by the same amount anyway. Shifting the
    elements and dropping the key is what keeps the proxy legal: coordinates are
    limited to [-16, 32], and a model taller than a block cannot hold a +16 shift and
    stay inside that box. Rotating or scaling root transforms are left untouched -
    they cannot be represented by moving cuboids, and the renderer still applies them.
    """
    transform = model.get("transform")
    if not transform:
        return model
    if any(key in transform for key in ("matrix", "rotation", "left_rotation", "scale",
                                        "right_rotation", "post_rotation")):
        return model
    translation = transform.get("translation")
    if not translation:
        return model
    delta = tuple(float(value) * 16.0 for value in translation)
    if not any(abs(value) > 1e-9 for value in delta):
        return model
    baked = copy.deepcopy(model)
    for element in baked.get("elements", []):
        for key in ("from", "to"):
            if key in element:
                element[key] = [round(float(element[key][axis]) + delta[axis], 6)
                                for axis in range(3)]
        rotation = element.get("rotation")
        if isinstance(rotation, dict) and "origin" in rotation:
            rotation["origin"] = [round(float(rotation["origin"][axis]) + delta[axis], 6)
                                  for axis in range(3)]
    baked.pop("transform", None)
    # NeoForge inherits a root transform through the parent chain, so a proxy that
    # keeps the source block model as its parent would apply this shift a second
    # time. The marker tells the writer to reparent it to minecraft:block/block,
    # which carries no root transform.
    baked["__root_baked__"] = True
    return baked

def screen_jacobian(gui_rotation) -> list[tuple[float, float]]:
    """Screen-space shift per unit of model translation, at this camera rotation.

    The GUI projection is orthographic, so a translation moves every projected point
    by the same 2D amount: the Jacobian is constant. Three unit vectors give it.
    """
    from engine.icons.item_icon_preview import gui_screen_point

    # gui_screen_point normalizes around the model centre (p-8)/16, so it is affine in
    # p, not linear: take differences against the origin or the constant centre term
    # gets counted as a slope (that is what made centring over-translate by ~15x).
    origin = gui_screen_point([0.0, 0.0, 0.0], gui_rotation)[0]
    columns = []
    for axis in range(3):
        unit = [0.0, 0.0, 0.0]
        unit[axis] = 1.0
        shifted = gui_screen_point(unit, gui_rotation)[0]
        columns.append((shifted[0] - origin[0], shifted[1] - origin[1]))
    return columns


def translation_for_screen(offset_x: float, offset_y: float, gui_rotation
                           ) -> tuple[float, float, float]:
    """Minimal-length model translation whose projection shifts by (offset_x, offset_y).

    Solving in the camera plane (instead of hand-deriving dx=dz for yaw 225) keeps
    the centring exact at any yaw: an extra yaw must not change the camera, so the
    fit has to work in whatever projection the rotated display gives.
    """
    a = [column[0] for column in screen_jacobian(gui_rotation)]
    b = [column[1] for column in screen_jacobian(gui_rotation)]
    m00 = sum(value * value for value in a)
    m01 = sum(x * y for x, y in zip(a, b))
    m11 = sum(value * value for value in b)
    det = m00 * m11 - m01 * m01
    if abs(det) < 1e-12:
        return (0.0, 0.0, 0.0)
    ux = (m11 * offset_x - m01 * offset_y) / det
    uy = (-m01 * offset_x + m00 * offset_y) / det
    return tuple(a[i] * ux + b[i] * uy for i in range(3))
