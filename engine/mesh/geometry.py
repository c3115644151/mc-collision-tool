"""geometry layer of the mesh engine (see ARCHITECTURE.md)."""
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

from engine.mesh.constants import CELL_CENTER, FACE_CORNERS, FACE_SHADE, TILE
from engine.mesh.files import resolve_ref
def quad_positions(element: dict, face: str) -> list[list[float]] | None:
    """Four corners in block space (0..16), in FaceInfo order."""
    order = FACE_CORNERS.get(face)
    if order is None:
        return None
    # from/to 可以写成反的（美术用"负尺寸"表达镜像/翻转）。这里保持原样：原版就是按给定端点
    # 生成面，反转的轴会让这一面的绕序反过来，看到的是盒子的内表面（负尺寸壳件的玻璃罩就是这种
    # "负透视"写法）。按轴归一等于把它翻成普通盒子，外壳把内芯整个盖住，看上去只剩一团暗色。
    x0, y0, z0 = element.get("from", (0, 0, 0))
    x1, y1, z1 = element.get("to", (16, 16, 16))
    values = {"x0": x0, "x1": x1, "y0": y0, "y1": y1, "z0": z0, "z1": z1}
    return [[float(values[axis]) for axis in corner] for corner in order]
def _rodrigues(axis: tuple[float, float, float], radians: float) -> list[list[float]]:
    x, y, z = axis
    length = math.sqrt(x * x + y * y + z * z) or 1.0
    x, y, z = x / length, y / length, z / length
    c, s = math.cos(radians), math.sin(radians)
    t = 1 - c
    return [[t * x * x + c, t * x * y - s * z, t * x * z + s * y],
            [t * x * y + s * z, t * y * y + c, t * y * z - s * x],
            [t * x * z - s * y, t * y * z + s * x, t * z * z + c]]
def _matmul(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
def element_matrix(rotation: dict | None) -> list[list[float]] | None:
    """CuboidRotation: one axis+angle, or Euler x/y/z, optionally rescaled to stay inside the box."""
    if not rotation:
        return None
    matrix = None
    if rotation.get("axis") and rotation.get("angle") is not None:
        axis = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}[rotation["axis"]]
        matrix = _rodrigues(axis, math.radians(float(rotation["angle"])))
    else:
        if rotation.get("x"):
            matrix = _rodrigues((1.0, 0.0, 0.0), math.radians(float(rotation["x"])))
        if rotation.get("y"):
            ry = _rodrigues((0.0, 1.0, 0.0), math.radians(float(rotation["y"])))
            matrix = ry if matrix is None else _matmul(ry, matrix)
        if rotation.get("z"):
            rz = _rodrigues((0.0, 0.0, 1.0), math.radians(float(rotation["z"])))
            matrix = rz if matrix is None else _matmul(rz, matrix)
    if matrix is not None and rotation.get("rescale"):
        # 26.1 的 DEFAULT_RESCALE 是 false，只有显式 rescale 才动尺寸。转动平面里的最大分量决定
        # 拉伸：绕 x 转 45° 时 y/z 只剩 cos45，放大 1/cos45 让角点回到原位，而不是整行除 1.0。
        scale = max((abs(matrix[i][j]) for i in range(3) for j in range(3) if i != j), default=1.0)
        if 0.0 < scale < 1.0:
            matrix = [[value / scale for value in row] for row in matrix]
    return matrix
def rotate_corners(points: list[list[float]], rotation: dict | None) -> list[list[float]]:
    matrix = element_matrix(rotation)
    if matrix is None:
        return points
    origin = rotation.get("origin") or (8, 8, 8)
    return [apply_matrix(matrix, list(point), origin) for point in points]
def inverted_axes(element: dict | None) -> tuple[bool, bool, bool]:
    """Which of x/y/z this element writes back-to-front (negative size)."""
    if not element:
        return (False, False, False)
    low = element.get("from") or (0, 0, 0)
    high = element.get("to") or (16, 16, 16)
    return tuple(high[axis] < low[axis] for axis in range(3))
def uv_corners(face_data: dict, rect: tuple[int, int, int, int], atlas: tuple[int, int],
               element: dict | None = None, face: str | None = None) -> list[list[float]]:
    """CuboidFace.UVs + Quadrant shift, mapped into the texture's packed rectangle."""
    # uv 的两端可以写反（u1>u2 或 v1>v2）：美术用它表达镜像，游戏会把贴图跟着翻转。
    # 以前这里取 min/max 抹平了方向，被镜像的面就翻过来采样——麦捆堆的底面正是这样。
    # 方向要保留，只在越界时钳制。
    u1, v1, u2, v2 = face_data.get("uv", [0, 0, 16, 16])
    shift = int((face_data.get("rotation") or 0) // 90) % 4
    px, py, w, h = rect
    aw, ah = atlas
    # 反转轴不动 uv：原版 CuboidFace.UVs 直接收 json 的四个值，按顶点序号取值
    # （0/1 取 u1、2/3 取 u2），几何反了采样自然跟着反，再翻一次就成了双重镜像。
    def vertex(index: int) -> list[float]:
        shifted = (index + shift) % 4
        u = u1 if shifted in (0, 1) else u2
        v = v1 if shifted in (0, 3) else v2
        u = min(1.0, max(0.0, u / TILE))
        v = min(1.0, max(0.0, v / TILE))
        return [(px + u * w) / aw, (py + v * h) / ah]

    return [vertex(index) for index in range(4)]
def apply_matrix(matrix: list[list[float]], point: list[float], origin: tuple, sign: int = 1) -> list[float]:
    delta = [point[i] - origin[i] for i in range(3)]
    return [origin[i] + sign * sum(matrix[i][j] * delta[j] for j in range(3)) for i in range(3)]
def variant_matrix(x_deg: float, y_deg: float, z_deg: float = 0.0) -> list[list[float]] | None:
    """The blockstate per-variant x/y/z rotation, about the block centre as FaceBakery does.

    Two conventions are easy to get backwards, and both were: the game composes
    Quadrant.fromXYZAngles as Z o Y o X, i.e. X is applied *first*, and its block rotations turn
    the block the other way round from a right-handed positive angle. Baking a 270/90 variant with
    +x then +y put the piece on the wrong axes entirely; the parity gate against the game's own
    quads is what caught it.
    """
    if not (x_deg or y_deg or z_deg):
        return None
    matrix: list[list[float]] | None = None
    for axis, degrees in (((1.0, 0.0, 0.0), x_deg), ((0.0, 1.0, 0.0), y_deg), ((0.0, 0.0, 1.0), z_deg)):
        if not degrees:
            continue
        step = _rodrigues(axis, math.radians(-degrees))
        matrix = step if matrix is None else _matmul(step, matrix)
    return matrix
def root_transform(model: dict) -> dict | None:
    """The model's own root transform (NeoForge "transform": translation in blocks, rotation deg).

    Pieces authored above the block grid carry their whole body up by a fraction of a block here
    rather than by moving sixty elements: "transform": {"translation": [0, 1, 0]} is one block up.
    NeoForge composes it *inside* the variant rotation (ComposedModelState: parent.compose(root)),
    so the order is element -> root -> variant.
    """
    transform = model.get("transform")
    if not isinstance(transform, dict):
        return None
    translation = [float(value) * 16.0 for value in transform.get("translation", [0, 0, 0])]
    rotation = [float(value) for value in transform.get("rotation", [0, 0, 0])]
    scale = [float(value) for value in transform.get("scale", [1, 1, 1])]
    origin = [float(value) for value in transform.get("origin", [0, 0, 0])]
    matrix: list[list[float]] | None = None
    for axis, degrees in (((1.0, 0.0, 0.0), rotation[0]), ((0.0, 1.0, 0.0), rotation[1]),
                          ((0.0, 0.0, 1.0), rotation[2])):
        if not degrees:
            continue
        step = _rodrigues(axis, math.radians(degrees))
        matrix = step if matrix is None else _matmul(step, matrix)
    return {"matrix": matrix, "translation": translation, "scale": scale, "origin": origin}
def apply_root(point: list[float], root: dict | None) -> list[float]:
    if not root:
        return point
    origin = root["origin"]
    scale = root["scale"]
    delta = [(point[i] - origin[i]) * scale[i] for i in range(3)]
    matrix = root["matrix"]
    if matrix:
        delta = [sum(matrix[i][j] * delta[j] for j in range(3)) for i in range(3)]
    return [origin[i] + delta[i] + root["translation"][i] for i in range(3)]
def is_flat(element: dict) -> bool:
    """A zero-thickness element: a plane, not a box.

    Planes (glass panels, decals, single-sided leaves) need to be visible from both sides, but
    drawing every quad double-sided makes a closed box's underside paint over its top face. So only
    planes get a reversed twin.
    """
    x0, y0, z0 = element.get("from", [0, 0, 0])
    x1, y1, z1 = element.get("to", [16, 16, 16])
    return min(abs(x1 - x0), abs(y1 - y0), abs(z1 - z0)) < 1e-4
def quads_for(elements: list, textures: dict, rects: dict, atlas_size: tuple[int, int],
              matrix: list[list[float]] | None = None, root: dict | None = None,
              origin: tuple[float, float, float] = CELL_CENTER) -> list[dict]:
    quads = []
    for element in elements or []:
        shade = element.get("shade", True)
        rotation = element.get("rotation")
        flat = is_flat(element)
        # 平面元素不画面朝它自己那一轴的面：原版 UnbakedCuboidGeometry.bake 先算
        # drawXFaces/drawYFaces/drawZFaces（from.x==to.x 就整轴不画），再按面法线挑。
        # 不这么做的后果不是"多几个面"而是对拍差出一整类：一件多格件 352 面、游戏只烤 216 面。
        low = element.get("from") or [0, 0, 0]
        high = element.get("to") or [16, 16, 16]
        thick = [abs(float(high[i]) - float(low[i])) > 1e-9 for i in range(3)]
        # 一支轴上的面只有在**另外两支轴都有厚度**时才算一块面：原版那三个 draw*Faces 是这么写的
        # （from.z==to.z 只关掉 X/Y 面，Z 面照画——一张零厚的板子两面都看得到）。
        drawn_axes = [thick[(axis + 1) % 3] and thick[(axis + 2) % 3] for axis in range(3)]
        for face, face_data in (element.get("faces") or {}).items():
            axis = {"north": 2, "south": 2, "east": 0, "west": 0, "up": 1, "down": 1}.get(face)
            if face not in FACE_CORNERS:
                continue
            if axis is not None and not drawn_axes[axis]:
                continue
            ref = resolve_ref(textures, face_data.get("texture", ""))
            if ref is None or ref not in rects:
                continue
            positions = quad_positions(element, face)
            if not positions:
                continue
            positions = rotate_corners(positions, rotation)
            if root:
                positions = [apply_root(point, root) for point in positions]
            if matrix is not None:
                positions = [apply_matrix(matrix, point, origin) for point in positions]
            uv = uv_corners(face_data, rects[ref], atlas_size)
            factor = FACE_SHADE[face] if shade else 1.0
            # 负尺寸元素是"由内向外看"的一层壳（负尺寸壳件的玻璃罩）：只画它的内表面才算对。
            # 双面补画会把靠外的那个面也糊上去，壳就变成实心块，把里面的灯芯整个盖住。
            one_sided = any(inverted_axes(element))
            # texture / rect / atlas 是给对拍用的：uv 在片内是 0..1 的比例，乘回这张贴图的原生像素
            # 尺寸才是"第几个纹素"，和游戏导出的 texel 才可比。缺了它只能比图集坐标，而图集是工具
            # 自己拼的。
            quad = {"pos": positions, "uv": uv, "shade": factor, "oneSided": one_sided,
                    "texture": ref, "rect": list(rects[ref]), "atlas": list(atlas_size)}
            quads.append(quad)
            if flat:
                mirror = dict(quad)
                mirror["pos"] = list(reversed(positions))
                mirror["uv"] = list(reversed(uv))
                mirror["mirror"] = True
                quads.append(mirror)
    return quads
def order_two_sided(quads: list) -> tuple[list, int]:
    """Put the double-sided quads first and say how many vertices they own.

    The viewport draws everything once, then draws the back side of only the double-sided part
    (frames, leaves). A negative-size shell must not be painted from outside, so its quads
    go after that boundary.
    """
    two = [quad for quad in quads if not quad.get("oneSided")]
    one = [quad for quad in quads if quad.get("oneSided")]
    return two + one, 6 * len(two)
