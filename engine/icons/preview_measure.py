"""Visible-alpha measurements and the GUI camera translation."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Callable

from PIL import Image, ImageChops, ImageDraw

from engine.icons.gui_measure import apply_rotation, project_iso
from engine.icons.item_icon_proxy import rotate_for_display, rotate_relative_to_vanilla_gui
from engine.icons.preview_shade import (
    ALPHA_CUTOUT, FACE_VERTICES, apply_root_transform, face_is_front_facing,
    gui_screen_point,
)
from engine.icons.preview_sprites import (
    load_sprite, resolve_texture_reference, tinted_water_sprite,
)
from engine.icons.preview_render import (
    _coefficients, _element_points,
)

def visible_projected_measurements(model: dict, texture_resolver: Callable[[str], Path | None],
                                   pixels_per_unit: int = 8, preview_path: Path | None = None):
    """Return visible-alpha bounds and centroid in projected model units."""
    quads = []
    projected_all = []
    for element in model.get("elements", []):
        for face_name, face in element.get("faces", {}).items():
            if face_name not in FACE_VERTICES or not isinstance(face, dict):
                continue
            gui_rotation = model.get("display", {}).get("gui", {}).get("rotation", (30.0, 225.0, 0.0))
            # visible_projected_measurements 固定测 GUI 相机下的可见像素，
            # 必须与 Minecraft 一样剔除背面，否则背面（以及负尺寸灯罩被误
            # 当成实心块）会污染 fit 的尺寸与居中测量。
            if not face_is_front_facing(element, face_name, gui_rotation):
                continue
            # 与渲染同一套变换，否则 fit 算出的尺寸和游戏里差一个镜像。
            root_transform = model.get("transform")
            projected = [gui_screen_point(apply_root_transform(point, root_transform), gui_rotation)[0]
                          for point in _element_points(element, face_name)]
            projected_all.extend(projected)
            uv = face.get("uv")
            texture_ref = resolve_texture_reference(model, str(face.get("texture", "")))
            texture_path = texture_resolver(texture_ref) if texture_ref else None
            texture = load_sprite(texture_path) if texture_path else None
            texture = tinted_water_sprite(texture, texture_ref)
            uv_points = None
            if uv and texture:
                rotation = (int(face.get("rotation", 0)) // 90) % 4
                order = [(i + rotation) % 4 for i in range(4)]
                uv_points = []
                for index in order:
                    u = uv[0] if index in (0, 1) else uv[2]
                    v = uv[1] if index in (0, 3) else uv[3]
                    uv_points.append((u * texture.width / 16.0, v * texture.height / 16.0))
            quads.append((projected, texture, uv_points))

    if not projected_all:
        return None
    min_x = min(point[0] for point in projected_all)
    max_x = max(point[0] for point in projected_all)
    min_y = min(point[1] for point in projected_all)
    max_y = max(point[1] for point in projected_all)
    padding = pixels_per_unit * 2
    width = max(1, int((max_x - min_x) * pixels_per_unit) + padding * 2)
    height = max(1, int((max_y - min_y) * pixels_per_unit) + padding * 2)
    alpha_union = Image.new("L", (width, height), 0)

    for projected, texture, uv_points in quads:
        destination = [(padding + (x - min_x) * pixels_per_unit,
                        padding + (y - min_y) * pixels_per_unit) for x, y in projected]
        left = max(0, int(min(p[0] for p in destination)) - 1)
        top = max(0, int(min(p[1] for p in destination)) - 1)
        right = min(width, int(max(p[0] for p in destination)) + 2)
        bottom = min(height, int(max(p[1] for p in destination)) + 2)
        if right <= left or bottom <= top:
            continue
        face_mask = Image.new("L", (right - left, bottom - top), 0)
        local_dest = [(x - left, y - top) for x, y in destination]
        ImageDraw.Draw(face_mask).polygon(local_dest, fill=255)

        if texture is None or uv_points is None:
            face_alpha = face_mask
        else:
            coeff = _coefficients(local_dest, uv_points)
            if coeff is None:
                continue
            warped = texture.transform((right - left, bottom - top), Image.Transform.PERSPECTIVE,
                                       coeff, resample=Image.Resampling.NEAREST)
            face_alpha = ImageChops.multiply(warped.getchannel("A"), face_mask)
            # 与渲染路径一致：半透明 texel 在 alpha<128 时完全不可见，
            # 不能把它们算进图标的可视边界（否则 fit 会按透明边算尺寸）。
            face_alpha = face_alpha.point(lambda value: 255 if value >= ALPHA_CUTOUT else 0)
        alpha_union.paste(ImageChops.lighter(alpha_union.crop((left, top, right, bottom)), face_alpha), (left, top))

    bbox = alpha_union.getbbox()
    if bbox is None:
        return None
    alpha_crop = alpha_union.crop(bbox)
    total_alpha = 0
    weighted_x = 0.0
    weighted_y = 0.0
    for index, alpha in enumerate(alpha_crop.get_flattened_data()):
        if alpha:
            px = index % alpha_crop.width
            py = index // alpha_crop.width
            total_alpha += alpha
            weighted_x += (px + 0.5) * alpha
            weighted_y += (py + 0.5) * alpha
    center_x = min_x + (bbox[0] - padding + weighted_x / total_alpha) / pixels_per_unit
    center_y = min_y + (bbox[1] - padding + weighted_y / total_alpha) / pixels_per_unit
    if preview_path:
        preview_path.parent.mkdir(parents=True, exist_ok=True)
        alpha_union.save(preview_path)
    return {
        "bounds": (min_x + (bbox[0] - padding) / pixels_per_unit,
                   min_y + (bbox[1] - padding) / pixels_per_unit,
                   min_x + (bbox[2] - padding) / pixels_per_unit,
                   min_y + (bbox[3] - padding) / pixels_per_unit),
        "center": (center_x, center_y),
        "alpha_mass": total_alpha,
    }


def visible_projected_bounds(model: dict, texture_resolver: Callable[[str], Path | None],
                             pixels_per_unit: int = 8, preview_path: Path | None = None):
    """Return (x0,y0,x1,y1) of visible alpha in projected model units, or None."""
    result = visible_projected_measurements(model, texture_resolver, pixels_per_unit, preview_path)
    return result["bounds"] if result else None


def project_gui_translation(translation, gui_rotation):
    """Rough screen offset of a display translation, for drawing previews only.

    Minecraft applies the translation to model space before the GUI rotation, and
    the rotation also tilts by 30 degrees, so this yaw-only projection is an
    approximation. It is adequate for shifting a preview bitmap; it must not be
    inverted to solve for a centering translation, which is what produced the
    per-item offsets this pipeline no longer emits.
    """
    yaw_delta = float(gui_rotation[1]) - 225.0
    vector = apply_rotation(tuple(float(v) for v in translation), [0.0, yaw_delta, 0.0], [0.0, 0.0, 0.0])
    return project_iso(vector)
