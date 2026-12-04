"""把模型拟合进 GUI 槽位：等距相机下的平移与缩放，含贴底与比例目标。"""
from __future__ import annotations

import copy
import math
from typing import Any

from engine.icons.proxy_constants import (GUI_FLOOR_Y, GUI_ICON_TARGET_PX, MAX_PROJECTED_ICON_PIXELS,
                                       TARGET_BLOCK_SIZE, VANILLA_BLOCK_GUI)
from engine.icons.proxy_geometry import (geometry_bounds, gui_icon_target_px, screen_jacobian,
                                          translation_for_screen)
from engine.icons.gui_measure import corners, project_iso


def fit_gui_projection(model: dict[str, Any], texture_resolver,
                       target_px: float = GUI_ICON_TARGET_PX,
                       floor_anchor: bool = False,
                       gui_rotation=None):
    """Fit an icon by its texture-visible GUI projection, not its 3D AABB.

    ``normalize_to_block`` scales by the longest axis-aligned edge, but Minecraft
    draws a 30-degree isometric projection. A flat piece and a tall piece can
    share an AABB edge and still render at wildly different sizes; an asymmetric
    a bowl-shaped piece can project well off-centre. This pass measures the alpha-visible
    projection in the vanilla GUI camera, scales the geometry so its longest
    visible edge reaches ``target_px`` slot pixels, then translates the geometry
    so the visible centroid sits at slot centre. Geometry-space translation is
    used rather than ``display.gui.translation`` because Minecraft applies that
    translation *before* the GUI rotation: a y translation moves the icon up
    less than its raw value, while x/z translations are rotated into the screen.

    ``texture_resolver`` maps a texture reference to a PNG path; it is the same
    resolver the preview and gates use, so the fit and the measurement agree.

    ``floor_anchor`` puts the visible bottom edge on the vanilla full-block
    slot floor instead of the slot centre. Models shorter than one block do not
    reach the slot's top/bottom edges, so like a vanilla carpet (modelled at
    y=0..1 with no GUI translation) their icon should sit on the slot floor,
    not float in the middle. Only the vertical target changes; x stays centred.
    """
    from engine.icons.item_icon_preview import visible_projected_measurements

    # Measurements read the camera from display.gui, so decide the rotation first:
    # an extra yaw is a *display* rotation, never a geometry rotation (rotating an
    # axis-aligned box's corners reshapes it — squashed, flipped or torn apart).
    extra_rotation = tuple(gui_rotation or
                           model.get("display", {}).get("gui", {}).get("rotation",
                                                                     VANILLA_BLOCK_GUI["rotation"]))
    working = copy.deepcopy(model)
    working.setdefault("display", {}).setdefault("gui", {})["rotation"] = list(extra_rotation)

    measured = visible_projected_measurements(
        working, texture_resolver, pixels_per_unit=16)
    if measured is None:
        return None
    bounds = measured["bounds"]
    longest = max(bounds[2] - bounds[0], bounds[3] - bounds[1])
    if longest <= 1e-8:
        return None

    # The projected size is measured before GUI scale (0.625), so convert the
    # target slot pixels back into projected model units.
    gui_scale = float(VANILLA_BLOCK_GUI["scale"][0])
    target_units = target_px / gui_scale
    # Unlike normalize_to_block, this pass sizes by what is actually visible:
    # every icon, flat or tall, lands on the same visible long edge so the slot
    # reads consistently. The geometry is checked against the model-format bounds
    # after scaling and stepped back if the fitted shape would overflow them.
    scale = target_units / longest

    fitted = copy.deepcopy(working)
    def scale_point(point):
        return [round(8.0 + (value - 8.0) * scale, 6) for value in point]
    def transform_element(element, transform):
        for key in ("from", "to", "origin"):
            if key in element:
                element[key] = transform(element[key])
        rotation = element.get("rotation")
        if isinstance(rotation, dict) and "origin" in rotation:
            rotation["origin"] = transform(rotation["origin"])
    for element in fitted.get("elements", []):
        transform_element(element, scale_point)

    after_scale = visible_projected_measurements(
        fitted, texture_resolver, pixels_per_unit=16)
    if after_scale is None:
        return None
    bounds = after_scale["bounds"]
    centre_x = (bounds[0] + bounds[2]) * 0.5
    centre_y = (bounds[1] + bounds[3]) * 0.5


    # 居中：在相机平面里解平移。yaw 225 时它退化成旧的 dx=dz 结论（最小范数解
    # 把横向偏移均分给 x 与 z），换到别的 yaw 仍然精确。
    if floor_anchor:
        # 矮模型贴地: 可见下边缘(bounds[3])对齐满格方块的槽底。
        offset = (-centre_x, GUI_FLOOR_Y - bounds[3])
    else:
        offset = (-centre_x, -centre_y)
    dx, dy, dz = translation_for_screen(offset[0], offset[1], extra_rotation)

    def recenter_point(point):
        return [round(point[0] + dx, 6),
                round(point[1] + dy, 6),
                round(point[2] + dz, 6)]
    for element in fitted.get("elements", []):
        transform_element(element, recenter_point)

    fitted.setdefault("display", {})["gui"] = copy.deepcopy(VANILLA_BLOCK_GUI)
    fitted["display"]["gui"]["rotation"] = list(extra_rotation)
    final = visible_projected_measurements(
        fitted, texture_resolver, pixels_per_unit=16)
    if final is None:
        return None

    # Rasterisation rounds the recentred silhouette to whole texels, so a
    # perfectly solved centre can measure ~0.1px off. One correction pass with
    # the residual removes that bias. Use the visible-alpha bounding-box centre
    # here, the same measure the first pass used, so both passes agree on what
    # "centred" means; the alpha-weighted centre would fight it on asymmetric
    # shapes (a piece with a heavy base and a thin stem, for example).
    final_box = final["bounds"]
    residual_x = (final_box[0] + final_box[2]) * 0.5
    if floor_anchor:
        residual_y = final_box[3] - GUI_FLOOR_Y
    else:
        residual_y = (final_box[1] + final_box[3]) * 0.5
    if abs(residual_x) > 1e-4 or abs(residual_y) > 1e-4:
        residual_offset = ((-residual_x, GUI_FLOOR_Y - final_box[3]) if floor_anchor
                           else (-residual_x, -residual_y))
        rx, ry, rz = translation_for_screen(residual_offset[0], residual_offset[1],
                                            extra_rotation)
        def refine(point):
            return [round(point[0] + rx, 6),
                    round(point[1] + ry, 6),
                    round(point[2] + rz, 6)]
        for element in fitted.get("elements", []):
            transform_element(element, refine)
        final = visible_projected_measurements(
            fitted, texture_resolver, pixels_per_unit=16)
        if final is None:
            return None

    final_bounds = geometry_bounds(fitted)
    if final_bounds is None:
        return None
    return {
        "model": fitted,
        "fit_scale": scale,
        "fit_source_bounds": tuple(round(value, 6) for value in bounds),
        "fit_final_bounds": tuple(round(value, 6) for value in final_bounds),
        "fit_projected_bounds": tuple(round(value, 6) for value in final["bounds"]),
        "fit_projected_size": (
            round((final["bounds"][2] - final["bounds"][0]) * gui_scale, 4),
            round((final["bounds"][3] - final["bounds"][1]) * gui_scale, 4)),
        "fit_center": tuple(round(value * gui_scale, 4) for value in final["center"]),
    }
