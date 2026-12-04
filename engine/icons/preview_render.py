"""The projected renderer: quads to pixels, with a per-pixel depth buffer."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Callable

from PIL import Image, ImageChops, ImageDraw

from engine.icons.gui_measure import apply_rotation, project_iso
from engine.icons.item_icon_proxy import rotate_for_display, rotate_relative_to_vanilla_gui
from engine.icons.preview_shade import (
    ALPHA_CUTOUT, FACE_IDS, FACE_SHADE, FACE_VERTICES,
    GUI_VIEW_DIR, apply_alpha_cutout, apply_root_transform, face_is_front_facing,
    gui_screen_point, np_zero_ids,
)
from engine.icons.preview_sprites import (
    load_sprite, resolve_texture_reference, tinted_water_sprite,
)

def _coefficients(dst_points, src_points):
    """Perspective map from output-space destination corners to texture corners."""
    matrix, values = [], []
    for (x, y), (u, v) in zip(dst_points, src_points):
        matrix.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        values.append(u)
        matrix.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        values.append(v)
    n = 8
    for col in range(n):
        pivot = max(range(col, n), key=lambda row: abs(matrix[row][col]))
        matrix[col], matrix[pivot] = matrix[pivot], matrix[col]
        values[col], values[pivot] = values[pivot], values[col]
        div = matrix[col][col]
        if abs(div) < 1e-12:
            return None
        for j in range(col, n):
            matrix[col][j] /= div
        values[col] /= div
        for row in range(n):
            if row == col:
                continue
            factor = matrix[row][col]
            for j in range(col, n):
                matrix[row][j] -= factor * matrix[col][j]
            values[row] -= factor * values[col]
    return values


def _element_points(element: dict, face_name: str):
    low, high = element["from"], element["to"]
    points = []
    for xbit, ybit, zbit in FACE_VERTICES[face_name]:
        point = (high[0] if xbit else low[0], high[1] if ybit else low[1], high[2] if zbit else low[2])
        if element.get("rotation"):
            point = apply_rotation(point, element["rotation"], element.get("origin"))
        points.append(point)
    return points


def _project_view(point, view: str, camera_distance: float = 48.0):
    x, y, z = point[0] - 8.0, point[1] - 8.0, point[2] - 8.0
    if view == "perspective_front":
        # A Blockbench-like elevated front camera. Keep the camera slightly above
        # the model and far enough away that the 2:1 perspective reads naturally
        # without cropping multi-cell furniture.
        camera = (0.0, camera_distance * 0.25, -camera_distance)
        norm = (camera[1] ** 2 + camera[2] ** 2) ** 0.5
        forward = (0.0, -camera[1] / norm, -camera[2] / norm)
        right = (1.0, 0.0, 0.0)
        up = (0.0, forward[2], -forward[1])
        relative = (x - camera[0], y - camera[1], z - camera[2])
        depth = sum(relative[i] * forward[i] for i in range(3))
        if depth <= 1e-6:
            return (1e6, 1e6), depth
        focal = 42.0
        screen_x = sum(relative[i] * right[i] for i in range(3)) * focal / depth
        screen_y = -sum(relative[i] * up[i] for i in range(3)) * focal / depth
        return (screen_x, screen_y), depth
    if view == "front":
        return (x, -y), z
    if view == "side":
        return (z, -y), x
    if view == "top":
        return (x, -z), y
    return project_iso((x, y, z)), x * 0.612372 + y * 0.5 - z * 0.612372


def render_projected_icon(model: dict, texture_resolver: Callable[[str], Path | None],
                         gui_scale: tuple[float, float, float] = (0.625, 0.625, 0.625),
                         gui_rotation: tuple[float, float, float] = (30.0, 225.0, 0.0),
                         size: int = 64, view: str = "isometric",
                         depth_buffer: bool | None = None,
                         pixels_per_unit: float | None = None,
                         projection_offset: tuple[float, float] = (0.0, 0.0),
                         camera_distance: float = 48.0,
                         face_shade: dict[str, float] | None = None,
                         return_face_ids: bool = False):
    """Render a textured isometric icon approximation for visual batch QA.

    Uses source face UVs, texture alpha, an orthographic GUI projection, sorted
    cuboid faces, and simple block-face shading. It is deliberately a lightweight
    preview, not a replacement for Minecraft's GPU renderer.
    """
    if face_shade is None:
        face_shade = FACE_SHADE
    quads = []
    offset_for_buffer = projection_offset
    for element_index, element in enumerate(model.get("elements", [])):
        for face_name, face in element.get("faces", {}).items():
            if face_name not in FACE_VERTICES or not isinstance(face, dict):
                continue
            # Minecraft 做背面剔除；负尺寸 cube 的绕序翻转让内面成为正面。
            # 不剔除会把镂空灯罩画成实心块、让背面盖住正面细节。
            # 只在 GUI 等轴测视图剔除：GUI_VIEW_DIR 是该相机特有的视向，
            # front/side/top 等正交视图用于公告板/碰撞预览，相机方向不同，
            # 不能套用，否则会把那些视图的正面误剔除。
            if view == "isometric" and not face_is_front_facing(element, face_name, gui_rotation):
                continue
            if view == "isometric":
                # 直接复刻游戏的变换链：模型点经 display 旋转/缩放后正交投影。
                root_transform = model.get("transform")
                projections_and_depths = []
                for point in (apply_root_transform(raw, root_transform)
                              for raw in _element_points(element, face_name)):
                    screen, depth = gui_screen_point(point, gui_rotation)
                    projections_and_depths.append((
                        (screen[0] * gui_scale[0] + projection_offset[0],
                         screen[1] * gui_scale[1] + projection_offset[1]),
                        depth * gui_scale[2]))
                projected = [item[0] for item in projections_and_depths]
                depths = [item[1] for item in projections_and_depths]
                offset_for_buffer = (0.0, 0.0)
            else:
                points = [rotate_for_display(point, gui_rotation)
                          for point in _element_points(element, face_name)]
                scaled_points = [tuple(8.0 + (point[i] - 8.0) * gui_scale[i] for i in range(3)) for point in points]
                projections_and_depths = [_project_view(point, view, camera_distance) for point in scaled_points]
                projected = [item[0] for item in projections_and_depths]
                depths = [item[1] for item in projections_and_depths]
                offset_for_buffer = projection_offset
            depth = sum(depths) / len(depths)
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
            # 元素级 shade:false = 不参与面明暗（火焰/自发光），渲染时按 1.0 处理。
            # 这一条来自模型本身，不能靠"把贴图调亮"糊过去。
            shade_override = 1.0 if element.get("shade") is False else None
            quads.append((depth, face_name, projected, texture, uv_points, depths,
                          element_index, shade_override))

    # GUI 等轴测默认走逐像素 z-buffer：Minecraft 用深度缓冲决定遮挡，与 quad
    # 顺序无关；painter/元素顺序都无法同时正确处理所有模型（床要元素顺序、
# 负尺寸壳要深度顺序）。其它正交视图（公告板/碰撞预览）有 art-directed 叠放
    # 语义，保留 painter 深度排序。numpy 缺失时自动回退 painter。
    if depth_buffer is None:
        depth_buffer = view == "isometric"
    if depth_buffer:
        # pixels_per_unit 默认 None 在这里解析；painter 路径也会再次解析，
        # 但 z-buffer 路径在调用前就要用到它，不能把 None 传进去。
        ppm = pixels_per_unit or (size / 16.0)
        ids = np_zero_ids(size) if return_face_ids else None
        try:
            image = _render_projected_depth_buffer(quads, size, face_shade, view,
                                                   ppm, offset_for_buffer, ids)
            return (image, ids) if return_face_ids else image
        except ModuleNotFoundError as error:
            if error.name != "numpy":
                raise
            # Keep asset review usable in the project's minimal Pillow-only
            # environment. The painter fallback is approximate for intersecting
            # translucent faces, but is adequate for ordinary opaque BB cubes.

    ids = np_zero_ids(size) if return_face_ids else None
    output = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    pixels_per_unit = pixels_per_unit or (size / 16.0)
    # Minecraft 的方块模型没有逐 quad 深度排序：同一 render type 内就是按
    # 元素（再按面）的声明顺序绘制，后画的盖住先画的。GUI 等轴测必须照此，
# 否则按深度排序会让白色软垫盖住底座的颜色（实测），与游戏内不符。
    # quads 已经按元素顺序 append，所以等轴测视图直接按插入顺序绘制即可。
    # front/side/top 是公告板/碰撞预览用的正交视图，仍按深度排序让贴纸类
    # 前层可见。
    if view != "isometric":
        reverse_depth = view in ("front", "side", "perspective_front")
        quads = sorted(quads, key=lambda item: item[0], reverse=reverse_depth)
    for (_depth, face_name, projected, texture, uv_points, _vertex_depths,
         _element_index, shade_override) in quads:
        destination = [(size / 2 + (x + projection_offset[0]) * pixels_per_unit,
                        size / 2 + (y + projection_offset[1]) * pixels_per_unit) for x, y in projected]
        left = max(0, int(min(p[0] for p in destination)) - 1)
        top = max(0, int(min(p[1] for p in destination)) - 1)
        right = min(size, int(max(p[0] for p in destination)) + 2)
        bottom = min(size, int(max(p[1] for p in destination)) + 2)
        if right <= left or bottom <= top:
            continue
        local_dest = [(x - left, y - top) for x, y in destination]
        mask = Image.new("L", (right - left, bottom - top), 0)
        ImageDraw.Draw(mask).polygon(local_dest, fill=255)
        if texture is not None and uv_points is not None:
            coeff = _coefficients(local_dest, uv_points)
            if coeff is None:
                continue
            face_image = texture.transform(mask.size, Image.Transform.PERSPECTIVE, coeff,
                                           resample=Image.Resampling.NEAREST)
            face_image.putalpha(ImageChops.multiply(face_image.getchannel("A"), mask))
            apply_alpha_cutout(face_image)
        else:
            color = (160, 160, 160, 255)
            face_image = Image.new("RGBA", mask.size, color)
            face_image.putalpha(mask)

        shade = shade_override if shade_override is not None else face_shade[face_name]
        if shade != 1.0:
            red, green, blue, alpha = face_image.split()
            red = red.point(lambda value: int(value * shade))
            green = green.point(lambda value: int(value * shade))
            blue = blue.point(lambda value: int(value * shade))
            face_image = Image.merge("RGBA", (red, green, blue, alpha))
        layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        layer.alpha_composite(face_image, (left, top))
        output = Image.alpha_composite(output, layer)
    return (output, ids) if return_face_ids else output


def _render_projected_depth_buffer(quads, size: int, face_shade: dict[str, float], view: str,
                                   pixels_per_unit: float, projection_offset: tuple[float, float],
                                   face_ids_out=None) -> Image.Image:
    """Rasterize projected faces per pixel: barycentric depth, UV, texel fetch.

    A single perspective transform per quad (Pillow) cannot sample a face whose UV
    rectangle is degenerate or nearly so - flat foliage panels are exported with
    u1 == u2, and the matrix inversion then fails, which silently dropped the whole
    face. Barycentric interpolation over the same two triangles that carry the depth
    has no such singularity, and it is what the GPU actually does, so per-pixel UV
    interpolation replaces the per-quad transform.
    """
    import numpy as np

    output = np.zeros((size, size, 3), dtype=np.float64)
    alpha_buffer = np.zeros((size, size), dtype=np.float64)
    z_buffer = np.full((size, size), np.inf, dtype=np.float64)
    # 正交投影（本项目所有视图都是正交）下深度沿屏幕线性变化，直接按重心
    # 坐标插值 depth；逆深度插值是透视投影才用的，套在正交上会让平面 quad
    # 的深度非线性，相交处互相撕出破洞。
    keep_max = view in ("top", "isometric")  # 这些视图 depth 越大越靠近相机
    depth_init = -np.inf if keep_max else np.inf
    cutout = ALPHA_CUTOUT / 255.0

    for (_average_depth, face_name, projected, texture, uv_points, vertex_depths,
         element_index, shade_override) in quads:
        destination = [(size / 2 + (x + projection_offset[0]) * pixels_per_unit,
                        size / 2 + (y + projection_offset[1]) * pixels_per_unit) for x, y in projected]
        left = max(0, int(math.floor(min(p[0] for p in destination))))
        top = max(0, int(math.floor(min(p[1] for p in destination))))
        right = min(size, int(math.ceil(max(p[0] for p in destination))) + 1)
        bottom = min(size, int(math.ceil(max(p[1] for p in destination))) + 1)
        if right <= left or bottom <= top:
            continue
        shade = shade_override if shade_override is not None else face_shade[face_name]
        sprite = None
        if texture is not None and uv_points is not None:
            sprite = np.asarray(texture.convert("RGBA"), dtype=np.float64) / 255.0
            sprite_height, sprite_width = sprite.shape[0], sprite.shape[1]

        # 像素中心采样，与 GPU 的多边形覆盖规则一致（边界像素归入三角形）。
        grid_x, grid_y = np.meshgrid(np.arange(left, right) + 0.5,
                                     np.arange(top, bottom) + 0.5)
        region_depth = z_buffer[top:bottom, left:right]
        region_rgb = output[top:bottom, left:right]
        region_alpha = alpha_buffer[top:bottom, left:right]
        region_ids = (face_ids_out[top:bottom, left:right]
                      if face_ids_out is not None else None)
        face_id = element_index * 8 + FACE_IDS.get(face_name, 0)

        # 面可以是四边形，也可以是三角形（OBJ 全是三角面）。写死 [0,2,3] 会在三角面上越界。
        triangles = [(0, 1, 2)] if len(destination) == 3 else [(0, 1, 2), (0, 2, 3)]
        for triangle in triangles:
            points = [destination[index] for index in triangle]
            depths = [float(vertex_depths[index]) for index in triangle]
            (x0, y0), (x1, y1), (x2, y2) = points
            denominator = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
            if abs(denominator) < 1e-10:
                continue
            w0 = ((y1 - y2) * (grid_x - x2) + (x2 - x1) * (grid_y - y2)) / denominator
            w1 = ((y2 - y0) * (grid_x - x2) + (x0 - x2) * (grid_y - y2)) / denominator
            w2 = 1.0 - w0 - w1
            inside = (w0 >= -1e-7) & (w1 >= -1e-7) & (w2 >= -1e-7)
            if not inside.any():
                continue
            depth_map = np.full(inside.shape, depth_init, dtype=np.float64)
            depth_map[inside] = (w0[inside] * depths[0] + w1[inside] * depths[1]
                                 + w2[inside] * depths[2])
            compare_depth = -depth_map if keep_max else depth_map
            # 深度比较用 <=：原版 cutout/translucent 的深度测试是 GL_LEQUAL，
            # 深度相同的后画者胜。薄壁模型（玻璃杯壁、帐篷布面）大量出现等深重合，
            # 用 < 会让先画的面永远占优，与游戏挑中的面不同，整片面偏色。
            closer = inside & (compare_depth <= region_depth)

            if sprite is None:
                flat = tuple(int(160 * shade) for _ in range(3))
                region_rgb[closer] = flat
                region_alpha[closer] = 1.0
                region_depth[closer] = compare_depth[closer]
                if region_ids is not None:
                    region_ids[closer] = face_id
                continue

            u = (w0 * uv_points[triangle[0]][0] + w1 * uv_points[triangle[1]][0]
                 + w2 * uv_points[triangle[2]][0])
            v = (w0 * uv_points[triangle[0]][1] + w1 * uv_points[triangle[1]][1]
                 + w2 * uv_points[triangle[2]][1])
            # 纹素中心取样：UV 是纹素单位，向下取整就是该纹素。
            texel_u = np.clip(u.astype(np.int64), 0, sprite_width - 1)
            texel_v = np.clip(v.astype(np.int64), 0, sprite_height - 1)
            texel = sprite[texel_v, texel_u]
            opaque = closer & (texel[:, :, 3] >= cutout)
            if not opaque.any():
                continue
            region_rgb[opaque] = texel[:, :, :3][opaque] * shade
            region_alpha[opaque] = 1.0
            region_depth[opaque] = compare_depth[opaque]
            if region_ids is not None:
                region_ids[opaque] = face_id

    rgba = np.zeros((size, size, 4), dtype=np.uint8)
    rgba[:, :, :3] = np.clip(output * 255.0, 0, 255).astype(np.uint8)
    rgba[:, :, 3] = np.clip(alpha_buffer * 255.0, 0, 255).astype(np.uint8)
    return Image.fromarray(rgba, mode="RGBA")
