"""Shading, face ids and root transforms for the GUI icon preview."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Callable

from PIL import Image, ImageChops, ImageDraw

from engine.icons.gui_measure import apply_rotation, project_iso
from engine.icons.item_icon_proxy import rotate_for_display, rotate_relative_to_vanilla_gui

FACE_VERTICES = {
    # The underside must use the low-y plane. Using ybit=1 projected it onto
    # the top face, where its 0.55 face shade looked like a false shadow.
    "down": ((0, 0, 1), (0, 0, 0), (1, 0, 0), (1, 0, 1)),
    "up": ((0, 1, 0), (0, 1, 1), (1, 1, 1), (1, 1, 0)),
    "north": ((1, 1, 0), (1, 0, 0), (0, 0, 0), (0, 1, 0)),
    "south": ((0, 1, 1), (0, 0, 1), (1, 0, 1), (1, 1, 1)),
    "west": ((0, 1, 0), (0, 0, 0), (0, 0, 1), (0, 1, 1)),
    "east": ((1, 1, 1), (1, 0, 1), (1, 0, 0), (1, 1, 0)),
}


# project_iso 的视点不变方向（display 空间）。相机从 (+x,+y,+z) 看向模型，
# 法线与它点乘为正的面朝相机、是正面；为负的是背面。Minecraft 方块模型做
# 背面剔除，离线预览必须一致，否则：负尺寸灯罩（from>to，绕序翻转、法线朝内）
# 会被画成实心块，背面也会盖住正面细节。
GUI_VIEW_DIR = (1.0, math.sqrt(2.0) * math.tan(math.radians(30.0)), -1.0)

# 镂空（cutout）渲染类型的丢弃阈值是 alpha < 0.1，不是 0.5：原版
# rendertype_cutout 的片元着色器写的是 "if (color.a < 0.1) discard;"，保留下来的
# 像素以原色直接写入（cutout 不开混合，所以半透明像素显示为全色）。阈值取 128
# 会把 0.1–0.5 之间的像素整片丢掉，贴地件、灯罩和支架件的边缘因此比游戏里窄一圈。
ALPHA_CUTOUT = 26

# GUI 物品图标没有任何方向明暗：ItemFeatureRenderer.renderItem 把烘焙 quad 直接
# putBakedQuad 到 render type 缓冲，只传 light coords（GUI 为 FULL_BRIGHT）与图层
# tint，从不读 quad 的 materialInfo().shade()。那个 shade 标志的唯一消费者是
# BlockModelLighter（方块/区块渲染，见 BlockModelLighter.java:207 与 :220），
# 走不到物品路径。所以图标上每个面都是全亮：面颜色 = 纹理色 × tint。
# 之前按 FaceBakery 的方向常量（up 1.0 / down 0.5 / 南北 0.8 / 东西 0.6）乘一遍，
# 恰好让侧面多的图标整体偏暗约 20%，这就是「剪影 IoU=1.000 但 rgb 差 40+」的来源。
SHADE_GAME = {"up": 1.0, "down": 1.0, "north": 0.40, "south": 0.40,
             "west": 0.60, "east": 0.65}
SHADE_FLAT = {"up": 1.0, "down": 1.0, "north": 1.0, "south": 1.0,
              "west": 1.0, "east": 1.0}

# 真机实测的有效明暗表（见 diag_gui_shading.py 与 design/item-icon-gui.md）：
# 把真机截图的像素按面归类后除以平面渲染，n/s=0.40、e/w=0.60/0.65、up/down=1.0，
# 且该倍率在各亮度带恒定（纯乘法，不是 gamma）。这是默认档，离线预览据此与游戏对齐。
# 某些模型（薄片、贴花、金属反光面）加上阴影反而更难看，可以按物品切到 flat。
SHADE_PROFILES = {"game": SHADE_GAME, "flat": SHADE_FLAT}
FACE_SHADE = SHADE_GAME

# 强度是 game 表的线性插值系数：0 = 不乘明暗（等同 flat），1 = 真机实测值，
# 允许 >1（压得更狠）。单物品常常两者都不满意——火盆这类自带亮面的模型开 1.0 发暗、
# 关掉又发亮，需要中间值，所以档位从"二选一"改成连续量。
SHADE_STRENGTH_MIN = 0.0
SHADE_STRENGTH_MAX = 1.5


def clamp_shade_strength(strength: float) -> float:
    try:
        value = float(strength)
    except (TypeError, ValueError):
        return 1.0
    return max(SHADE_STRENGTH_MIN, min(SHADE_STRENGTH_MAX, value))


def shade_strength_profile(strength: float) -> dict[str, float]:
    """Per-face multipliers at a shading strength (linear between flat and game)."""
    factor = clamp_shade_strength(strength)
    return {face: round(1.0 - factor * (1.0 - value), 4)
            for face, value in SHADE_GAME.items()}


def apply_shade_strength(image: Image.Image, strength: float) -> Image.Image:
    """整体亮度倍率，alpha 不动。

    这就是"把强度烘进贴图"的效果：面明暗本身是乘法，贴图整体乘 s 与
    "先算平面渲染再乘 s"等价，所以预览不需要再模拟一套虚拟光照。
    """
    factor = clamp_shade_strength(strength)
    if abs(factor - 1.0) < 1e-4:
        return image
    lookup = [min(255, max(0, int(round(value * factor)))) for value in range(256)]
    red, green, blue, alpha = image.split()
    return Image.merge("RGBA", (red.point(lookup), green.point(lookup),
                                blue.point(lookup), alpha))


def shade_profile(name: str | None = None, strength: float | None = None) -> dict[str, float]:
    """Resolve a shading profile; an explicit strength wins over the named profile."""
    if strength is not None:
        return shade_strength_profile(strength)
    if not name:
        return SHADE_GAME
    if str(name) == "flat":
        return SHADE_FLAT
    return SHADE_PROFILES.get(str(name), SHADE_GAME)

# 面朝向的编号，用于把真机与离线的色差按面归因（诊断脚本 diag_gui_shading.py）。
# 面 ID 缓冲区里存的是 element_index * 8 + 方向编号，这样同一方向但来自不同
# element 的面不会混在一起；方向用 id % 8 还原，element 用 id // 8。
# 0 保留为空像素。
FACE_IDS = {"down": 1, "up": 2, "north": 3, "south": 4, "west": 5, "east": 6}


def np_zero_ids(size: int):
    """Face-id buffer (uint8) for shading diagnostics; None when numpy is absent."""
    try:
        import numpy as np
    except ModuleNotFoundError as error:
        if error.name != "numpy":
            raise
        return None
    return np.zeros((size, size), dtype=np.uint16)


def apply_alpha_cutout(image: Image.Image) -> Image.Image:
    """把纹理面的 alpha 硬裁成 0 或 255，模拟 ALPHA_CUTOUT 0.5。"""
    alpha = image.getchannel("A").point(lambda value: 255 if value >= ALPHA_CUTOUT else 0)
    image.putalpha(alpha)
    return image


def _face_outward_normal(element: dict, face_name: str):
    """面的绕序法线（模型空间）。负尺寸 cube 绕序翻转，法线自然朝内，
    这正是 Minecraft 实现「内面可见」镂空灯罩的机制。"""
    pts = _element_points(element, face_name)
    a, b, c = pts[0], pts[1], pts[2]
    ux, uy, uz = (b[i] - a[i] for i in range(3))
    vx, vy, vz = (c[i] - a[i] for i in range(3))
    nx, ny, nz = (uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx)
    mag = math.sqrt(nx * nx + ny * ny + nz * nz)
    if mag < 1e-9:
        return None
    return (nx / mag, ny / mag, nz / mag)


ROOT_ORIGIN_DEFAULTS = {
    "corner": (0.0, 0.0, 0.0),
    "center": (8.0, 8.0, 8.0),
    "opposing-corner": (16.0, 16.0, 16.0),
}


def root_origin(transform):
    """Root transform origin in model units; defaults to the opposing corner."""
    origin = transform.get("origin", "opposing-corner")
    if isinstance(origin, str):
        return ROOT_ORIGIN_DEFAULTS.get(origin, ROOT_ORIGIN_DEFAULTS["opposing-corner"])
    return tuple(float(value) * 16.0 for value in origin)


def _root_axis_rotations(value):
    if not value:
        return []
    if isinstance(value, dict):
        return [value]
    return list(value)


def _rotate_about_axis(point, axis, degrees):
    angle = math.radians(float(degrees))
    cosine, sine = math.cos(angle), math.sin(angle)
    x, y, z = point
    if axis == "x":
        return (x, y * cosine - z * sine, y * sine + z * cosine)
    if axis == "y":
        return (x * cosine + z * sine, y, -x * sine + z * cosine)
    return (x * cosine - y * sine, x * sine + y * cosine, z)


def apply_root_transform(point, transform):
    """Apply a NeoForge model root transform ("transform" at the model root).

    The entries are applied in the documented order - translation, left rotation,
    scale, right rotation - composed about the transform origin, and the result is
    baked into the geometry *before* the item display transform. The translation is
    given in blocks rather than 1/16 blocks, so [0, 1, 0] raises the whole model by
    a full block; ignoring it drew such icons 16 units off and left the game's icon
    clipped to one corner of the slot.
    """
    if not transform:
        return point
    origin = root_origin(transform)
    translation = transform.get("translation", (0.0, 0.0, 0.0))
    local = (point[0] - origin[0] + float(translation[0]) * 16.0,
             point[1] - origin[1] + float(translation[1]) * 16.0,
             point[2] - origin[2] + float(translation[2]) * 16.0)
    for entry in _root_axis_rotations(transform.get("rotation") or transform.get("left_rotation")):
        for axis, degrees in entry.items():
            local = _rotate_about_axis(local, str(axis).lower(), degrees)
    scale = transform.get("scale", (1.0, 1.0, 1.0))
    local = (local[0] * float(scale[0]), local[1] * float(scale[1]), local[2] * float(scale[2]))
    for entry in _root_axis_rotations(transform.get("right_rotation") or transform.get("post_rotation")):
        for axis, degrees in entry.items():
            local = _rotate_about_axis(local, str(axis).lower(), degrees)
    return (local[0] + origin[0], local[1] + origin[1], local[2] + origin[2])


def _mat_mul(a, b):
    return tuple(tuple(sum(a[row][k] * b[k][col] for k in range(3)) for col in range(3))
                 for row in range(3))


def _mat_apply(matrix, vector):
    return tuple(sum(matrix[row][k] * vector[k] for k in range(3)) for row in range(3))


def gui_rotation_matrix(rotation):
    """ItemTransform rotation as Rx * Ry * Rz, matching Quaternionf.rotationXYZ."""
    rx, ry, rz = (math.radians(float(value)) for value in rotation)
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    rotate_x = ((1.0, 0.0, 0.0), (0.0, cx, -sx), (0.0, sx, cx))
    rotate_y = ((cy, 0.0, sy), (0.0, 1.0, 0.0), (-sy, 0.0, cy))
    rotate_z = ((cz, -sz, 0.0), (sz, cz, 0.0), (0.0, 0.0, 1.0))
    return _mat_mul(rotate_x, _mat_mul(rotate_y, rotate_z))


def gui_screen_point(point, rotation):
    """Project one model point the way the game draws a GUI item.

    ItemTransform.apply translates, rotates around X, Y then Z, scales, and centers
    the unit cube; the GUI item camera then looks down -Z with +Y up. So screen X is
    the rotated X and screen Y is minus the rotated Y - not a hand-built isometric
    basis. Building that basis by hand picked the mirrored handedness (screen X came
    out as +(x+z) instead of -(x+z) after the 225 degree yaw), which reflected every
    asymmetric model left-to-right against the real icon.
    """
    matrix = gui_rotation_matrix(rotation)
    normalized = ((point[0] - 8.0) / 16.0, (point[1] - 8.0) / 16.0, (point[2] - 8.0) / 16.0)
    rotated = _mat_apply(matrix, normalized)
    return (rotated[0] * 16.0, -rotated[1] * 16.0), rotated[2]


def face_is_front_facing(element: dict, face_name: str, gui_rotation) -> bool:
    """按 Minecraft 的背面剔除规则判断这个面在 GUI 相机下是否可见。"""
    normal = _face_outward_normal(element, face_name)
    if normal is None:
        return True
    # 相机沿 -Z 看，旋转后法线 z 为正的面才朝向相机。
    rotated = _mat_apply(gui_rotation_matrix(gui_rotation), normal)
    return rotated[2] > 1e-6

def _element_points(element: dict, face_name: str):
    low, high = element["from"], element["to"]
    points = []
    for xbit, ybit, zbit in FACE_VERTICES[face_name]:
        point = (high[0] if xbit else low[0], high[1] if ybit else low[1], high[2] if zbit else low[2])
        if element.get("rotation"):
            point = apply_rotation(point, element["rotation"], element.get("origin"))
        points.append(point)
    return points
