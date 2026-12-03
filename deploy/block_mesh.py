#!/usr/bin/env python3
"""Turn a block model into the quads a browser can draw, plus one atlas image.

The tuner needs the model as geometry, not as a picture: three orthographic renders let you look at
a piece but not orbit it or drag a box around. The job is (a) merge the parent chain, (b) pack the
textures into one shelf-packed atlas, (c) emit four corners and four uvs per face exactly the way
net/minecraft/client/renderer/FaceInfo.java and CuboidRotation order them, with the shading factor
Minecraft would use.

Three things this file must get right, because a plausible approximation looks like a broken mod
rather than a wrong viewer: corner order (a mirrored quad flips the uv), the uv quadrant shift
(rotation=90 moves which corner is "first"), and animation frames (a 64x576 strip is nine frames,
not one square).
"""
from __future__ import annotations

import io
import functools
import json
import math
import re
from pathlib import Path

from PIL import Image

import project_paths
from normalize_item_icons import resolve_texture
from project_paths import ROOT

TILE = 16.0
MAX_CELL = 512      # one texture may occupy this much of the atlas before it is scaled down
ATLAS_MAX = 4096    # the atlas never grows past this; shelf packing stops adding shelves
CELL_CENTER = (8.0, 8.0, 8.0)

# Minecraft's own face brightness (net/minecraft/client/renderer/LevelRenderer.getLightColor offsets,
# read back from the shipped game): north/south 0.40, west 0.60, east 0.65, up/down 1.00.
FACE_SHADE = {"north": 0.4, "south": 0.4, "west": 0.6, "east": 0.65, "up": 1.0, "down": 1.0}

# Four corners per face in FaceInfo order (counter-clockwise seen from outside).
FACE_CORNERS = {
    "north": (("x1", "y1", "z0"), ("x1", "y0", "z0"), ("x0", "y0", "z0"), ("x0", "y1", "z0")),
    "south": (("x0", "y1", "z1"), ("x0", "y0", "z1"), ("x1", "y0", "z1"), ("x1", "y1", "z1")),
    "west": (("x0", "y1", "z0"), ("x0", "y0", "z0"), ("x0", "y0", "z1"), ("x0", "y1", "z1")),
    "east": (("x1", "y1", "z1"), ("x1", "y0", "z1"), ("x1", "y0", "z0"), ("x1", "y1", "z0")),
    "up": (("x0", "y1", "z0"), ("x0", "y1", "z1"), ("x1", "y1", "z1"), ("x1", "y1", "z0")),
    "down": (("x0", "y0", "z1"), ("x0", "y0", "z0"), ("x1", "y0", "z0"), ("x1", "y0", "z1")),
}

CELL_PROPS = ("layer", "column", "row")
_GEOMETRY: dict[str, tuple] = {}
_FACE_TEXTURES: dict[str, tuple] = {}


def _model_file(namespace: str, relative: str) -> Path | None:
    if namespace == "minecraft":
        # Vanilla models are not copied into src/main/resources; NeoGradle unpacks them.
        neo = ROOT / "build" / "neoForm"
        if neo.is_dir():
            for step in sorted(neo.iterdir()):
                candidate = (step / "steps" / "transformSource" / "transformed"
                             / "assets" / "minecraft" / "models" / f"{relative}.json")
                if candidate.is_file():
                    return candidate
        return None
    candidate = ROOT / "src/main/resources/assets" / namespace / "models" / f"{relative}.json"
    return candidate if candidate.is_file() else None


# 切换方块时要重算整族变体；同一批模型文件被反复读几十次，磁盘与 json 解码成了主要成本。
# 按 (path, mtime) 缓存，改完模型文件下次请求就自动失效。
_MODEL_CACHE: dict[str, tuple[float, dict]] = {}


def _read_model_file(path) -> dict:
    stamp = path.stat().st_mtime_ns
    hit = _MODEL_CACHE.get(str(path))
    if hit and hit[0] == stamp:
        return hit[1]
    data = json.loads(path.read_text(encoding="utf-8"))
    _MODEL_CACHE[str(path)] = (stamp, data)
    return data


def load_model(model_id: str) -> dict:
    """Merge the parent chain: elements and textures inherit, the child wins."""
    namespace, separator, relative = model_id.partition(":")
    if not separator:
        namespace, relative = project_paths.mod_id(), model_id
    candidates = [relative] if "/" in relative else [f"block/{relative}", f"item/{relative}"]
    path = next((found for found in (_model_file(namespace, rel) for rel in candidates) if found), None)
    if path is None:
        return {"textures": {}, "elements": None, "display": {}, "missing": True, "model": model_id}
    data = _read_model_file(path)
    parent = data.get("parent")
    base: dict = {"textures": {}, "elements": None, "display": {}}
    if parent and "/" in parent:
        base = load_model(parent)
    elif parent:
        base = load_model(f"{namespace}:{parent}")
    merged = dict(base)
    merged["textures"] = {**(base.get("textures") or {}), **(data.get("textures") or {})}
    if data.get("elements") is not None:
        merged["elements"] = data["elements"]
    merged["display"] = {**(base.get("display") or {}), **(data.get("display") or {})}
    if data.get("loader"):
        merged["loader"] = data["loader"]
    for key in ("model", "mtl_override", "automatic_culling", "shade_quads", "flip_v",
                "transform", "part_visibility"):
        if key in data:
            merged[key] = data[key]
    return merged


def resolve_ref(textures: dict, ref: str, depth: int = 0) -> str | None:
    if depth > 8:
        return None
    value = (textures or {}).get(ref, ref)
    if isinstance(value, str) and value.startswith("#"):
        return resolve_ref(textures, value[1:], depth + 1)
    return value if isinstance(value, str) else None


def frame_zero(image: Image.Image) -> Image.Image:
    """Crop the first frame out of an animation strip.

    A .mcmeta animation stacks square frames down the png (64x576 = nine 64x64 frames). Sampling the
    whole strip is why fire and clock dials render as noise: the atlas cell would squeeze nine
    frames into one square. Frame 0 is what a static preview should show.
    """
    width, height = image.size
    if height > width and width > 0:
        frame = width
        if height % frame == 0:
            return image.crop((0, 0, frame, frame))
    return image


def texture_image(path: Path) -> Image.Image:
    image = Image.open(path).convert("RGBA")
    meta = path.with_suffix(".png.mcmeta")
    if not meta.is_file():
        alt = Path(str(path) + ".mcmeta")
        meta = alt if alt.is_file() else meta
    # 只有真的带 .mcmeta 的才是动画条带。没有描述文件的"高图"是美术用一列像素当格子画的
    # （彩灯的纸笼就是 32x128 里排了四行纹理），裁掉第一帧会把整张图压成一块实色。
    return frame_zero(image) if meta.is_file() else image


def element_refs(elements: list, textures: dict) -> list[str]:
    refs: list[str] = []
    for element in elements or []:
        for face in (element.get("faces") or {}).values():
            ref = resolve_ref(textures, face.get("texture", ""))
            if ref and ref not in refs:
                refs.append(ref)
    return refs


def atlas_for_refs(refs: list[str]) -> tuple[Image.Image | None, dict, tuple[int, int]]:
    """Shelf-pack textures, each cell keeping its own aspect ratio.

    Cells are not square and not uniform: a 32x16 plank and a 16x16 frame both need their own
    pixels, and uv is expressed in the 0..16 space regardless, so the mapping goes through the
    packed rectangle instead of a shared cell size. There is no texture-count ceiling either -- a
    twelve-element board with twelve distinct textures used to lose faces past the eighth.
    """
    images = []
    for ref in refs:
        path = resolve_texture(ROOT, ref)
        if path is None or not Path(path).is_file():
            continue
        try:
            images.append((ref, texture_image(Path(path))))
        except Exception:
            continue
    if not images:
        return None, {}, (0, 0)
    sized = []
    for ref, image in images:
        width, height = image.size
        scale = min(1.0, MAX_CELL / max(width, height, 1))
        if scale < 1.0:
            image = image.resize((max(1, int(width * scale)), max(1, int(height * scale))), Image.NEAREST)
        sized.append((ref, image))
    placements: dict[str, tuple[int, int, int, int]] = {}
    x = 0
    y = 0
    shelf = 0
    width_total = 0
    for ref, image in sized:
        if x + image.width > ATLAS_MAX:
            x = 0
            y += shelf
            shelf = 0
        placements[ref] = (x, y, image.width, image.height)
        x += image.width
        width_total = max(width_total, x)
        shelf = max(shelf, image.height)
    height_total = y + shelf
    atlas = Image.new("RGBA", (max(1, width_total), max(1, height_total)), (0, 0, 0, 0))
    for ref, image in sized:
        px, py, _, _ = placements[ref]
        atlas.alpha_composite(image, (px, py))
    return atlas, placements, atlas.size


def atlas_for(model: dict) -> tuple[Image.Image | None, dict, tuple[int, int]]:
    refs = element_refs(model.get("elements") or [], model.get("textures") or {})
    return atlas_for_refs(refs)


def quad_positions(element: dict, face: str) -> list[list[float]] | None:
    """Four corners in block space (0..16), in FaceInfo order."""
    order = FACE_CORNERS.get(face)
    if order is None:
        return None
    # from/to 可以写成反的（美术用"负尺寸"表达镜像/翻转）。这里保持原样：原版就是按给定端点
    # 生成面，反转的轴会让这一面的绕序反过来，看到的是盒子的内表面（彩灯的玻璃罩就是这种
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


FACE_AXES = {
    "north": (0, 1), "south": (0, 1),
    "east": (2, 1), "west": (2, 1),
    "up": (0, 2), "down": (0, 2),
}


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

    Arch, scarecrow and the wishing well carry their whole piece up by a fraction of a block here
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

    Planes (mirror glass, decals, single-sided leaves) need to be visible from both sides, but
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
        # 不这么做的后果不是"多几个面"而是对拍差出一整类：arch 的 352 面游戏只烤 216 面。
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
            # 负尺寸元素是"由内向外看"的一层壳（彩灯的玻璃罩）：只画它的内表面才算对。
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
    (mirror frames, leaves). A negative-size shell must not be painted from outside, so its quads
    go after that boundary.
    """
    two = [quad for quad in quads if not quad.get("oneSided")]
    one = [quad for quad in quads if quad.get("oneSided")]
    return two + one, 6 * len(two)


@functools.lru_cache(maxsize=512)
def state_models(block_id: str) -> list[str]:
    """Every distinct model the blockstate can point at (variants and multipart alike)."""
    path = project_paths.assets_root() / "blockstates" / f"{block_id.split(':')[-1]}.json"
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8")
    names = re.findall(r'"model"\s*:\s*"([^"]+)"', text)
    seen: list[str] = []
    for name in names:
        if name not in seen:
            seen.append(name)
    return seen


@functools.lru_cache(maxsize=512)
def model_quirks(block_id: str) -> dict:
    """Report the model families that only render correctly when the special cases are kept.

    Three of them combine in one asset (party_lights is the reference): elements written with
    from > to on some axis, a texture whose pixel rows are several frames inside one image, and a
    block that switches between two or more models (lit / unlit). None of them is an error, and
    each is invisible to a renderer that normalises boxes, crops textures to one frame, or only
    ever looks at the variant it loaded first.
    """
    negative: list[dict] = []
    textures: list[dict] = []
    for model_name in state_models(block_id):
        model = load_model(model_name)
        for index, element in enumerate(model.get("elements") or []):
            flipped = [
                axis for axis, low_key, high_key in (("x", "from", "to"), ("y", "from", "to"), ("z", "from", "to"))
                if float(element[low_key][("x", "y", "z").index(axis)]) > float(element[high_key][("x", "y", "z").index(axis)])
            ]
            if flipped:
                negative.append({"model": model_name, "element": index, "axes": flipped,
                                 "from": element["from"], "to": element["to"]})
        for ref in element_refs(model.get("elements") or [], model.get("textures") or {}):
            path = resolve_texture(ROOT, ref)
            if path is None or not Path(path).is_file():
                continue
            with Image.open(path) as handle:
                size = handle.size
            animated = path.with_suffix(".png.mcmeta").is_file() or Path(str(path) + ".mcmeta").is_file()
            spans = sorted({
                (round(float(face["uv"][1]), 4), round(float(face["uv"][3]), 4))
                for element in model.get("elements") or []
                for face in (element.get("faces") or {}).values()
                if resolve_ref(model.get("textures") or {}, face.get("texture", "")) == ref
                and isinstance(face.get("uv"), list) and len(face["uv"]) == 4
            })
            covered = max((max(span) - min(span) for span in spans), default=16.0)
            entry = {"ref": ref, "size": list(size), "animated": animated,
                     "v_spans": [list(span) for span in spans],
                     "v_rows": round(covered * size[1] / 16.0, 2),
                     # 一张“高图”被 uv 只取走一小段 = 几帧排在同一张图里；这不是错误，是画法
                     "frame_sheet": (not animated) and size[1] > size[0] and covered * size[1] / 16.0 < size[1] * 0.9}
            if entry not in textures:
                textures.append(entry)
    return {"models": state_models(block_id), "negative": negative, "textures": textures,
            "multi_variant": len(state_models(block_id)) > 1}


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

    Multi-cell blockstates name one model per cell: piano_l1_c2 is layer 1 (up y), column 2 (along
    x); bulletin_board_l0_c0_r1 is row 1 (along z) of a 3x3 board. A model without a cell suffix is
    the whole piece authored in absolute coordinates (a wishing well is 3 blocks wide), and moving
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


def variant_props(key: str) -> dict[str, str]:
    props = {}
    for part in key.split(","):
        name, _, value = part.partition("=")
        if name:
            props[name] = value
    return props


def representative_props(keys: list[dict]) -> dict[str, str]:
    """One value per property that is a *choice*, and none for properties that describe cells.

    A camp book has six poses, a tea pot three cup counts, and drawing every variant at once is
    what turned them into a pile of overlapping models. Cells are different: a piano's layers and
    columns are all real, so those keep every value.
    """
    chosen: dict[str, str] = {}
    for props in keys:
        for name, value in props.items():
            if name in CELL_PROPS:
                continue
            chosen.setdefault(name, value)
    if any(props.get("facing") == "north" for props in keys):
        chosen["facing"] = "north"
    return chosen


def variant_states(block_id: str) -> list[str]:
    """The blockstate's own state keys, in file order, so a variant can be chosen by name.

    Multipart blocks list parts rather than states; they get a single key because their
    conditional parts describe one standing piece, not alternative looks.
    """
    path = project_paths.assets_root() / "blockstates" / f"{block_id.split(':')[-1]}.json"
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    variants = data.get("variants") or {}
    if variants:
        return list(variants)
    return ["默认"]


def face_textures(model_id: str) -> tuple:
    """Which sheets each face of a model actually samples, resolved through the texture map.

    Two models with the same silhouette look different exactly when their faces read different
    sheets: party lights dark/lit are that case. A texture entry that no face uses (a plugin sheet,
    a particle alias) must not count, or every cosmetic fragment turns into a variant row.
    """
    if model_id in _FACE_TEXTURES:
        return _FACE_TEXTURES[model_id]
    try:
        model = load_model(model_id)
        textures = model.get("textures") or {}
        refs = []
        for element in model.get("elements") or []:
            for face in (element.get("faces") or {}).values():
                ref = face.get("texture")
                if not ref:
                    continue
                seen = set()
                key = ref[1:] if ref.startswith("#") else ref
                while key in textures and key not in seen:
                    seen.add(key)
                    key = str(textures[key])
                refs.append(key)
        signature = tuple(sorted(refs))
    except Exception:
        signature = ()
    _FACE_TEXTURES[model_id] = signature
    return signature

def model_geometry(model_id: str) -> tuple:
    """A model's silhouette, rounded — same numbers means the same look, whatever the texture.

    Deliberately does not build the atlas: this runs once per state while the block index loads,
    and packing textures there made the list take fourteen seconds.
    """
    if model_id in _GEOMETRY:
        return _GEOMETRY[model_id]
    try:
        model = load_model(model_id)
        if model.get("loader") or not model.get("elements"):
            _GEOMETRY[model_id] = ()
            return ()
        points = []
        for element in model["elements"]:
            for face in FACE_CORNERS:
                if face not in (element.get("faces") or {}):
                    continue
                corners = quad_positions(element, face)
                if corners:
                    points.extend(rotate_corners(corners, element.get("rotation")))
        signature = tuple(sorted(tuple(round(value, 2) for value in point) for point in points))
    except Exception:
        signature = ()
    _GEOMETRY[model_id] = signature
    return signature


def shape_key(state: str) -> tuple:
    """Variants are looks, not states: what counts is geometry, checked by the caller.

    layer/column/row pick a cell and facing spins the piece -- neither is a look. Numeric
    properties are NOT dropped here either: a camp book's count=3 is another model with another
    silhouette, and only the geometry signature decides whether two states look the same.
    """
    return ()


def shape_variants(block_id: str) -> list[dict]:
    """One entry per distinct look: identical silhouettes merge, cell selectors and facing never split.

    Variants blocks are grouped by geometry; multipart blocks (a coin pile's 964 conditional parts)
    become one variant per distinct model, because there is no state key to pick them by otherwise.
    """
    data = blockstate(block_id)
    if not data["variants"] and data["multipart"]:
        addressed = _cell_addressed_variants(block_id, data["multipart"])
        if addressed:
            return _drop_identical_rows(block_id, addressed)
        return _drop_identical_rows(block_id, _multipart_variants(block_id, data["multipart"]))
    states = variant_states(block_id)
    if len(states) <= 1:
        return [{"state": states[0] if states else "默认", "label": "默认", "states": states or ["默认"]}]
    groups: dict[tuple, dict] = {}
    for state in states:
        # 行 = 形状，不是贴图：格子属性在这里必须忽略（告示板 27 格不是 27 个变体），
        # 而"同一副骨架换了贴图"（彩灯暗/亮、硬币金/银/铜）是同一行里的另一种外观——
        # 归到 looks 里，由页面单独切换。把贴图碎片拆成行，列表就会被 240 个硬币模型淹掉。
        parts = blockstate_parts(block_id, state, cells=False)
        # 朝向必须进签名：对称度高的模型四个朝向网格相同（下面的 _drop_identical_rows 会把它们
        # 并回一行），而人字梯/蜂箱/酒桶这种不对称件每个方向的碰撞和外形都不同——把朝向丢掉，
        # 界面就只剩"各朝向"一行，用户再也选不到朝东那一套盒子。
        signature = tuple((model_geometry(model), round(x_deg, 2), round(y_deg, 2))
                          for model, x_deg, y_deg, _layer in parts)
        look = tuple(face_textures(model) for model, _x, _y, _layer in parts)
        entry = groups.get(signature)
        if entry is None:
            groups[signature] = {"state": state, "states": [state], "changed": variant_props(state),
                                "look_groups": {look: [state]}}
        else:
            entry["states"].append(state)
            entry["look_groups"].setdefault(look, []).append(state)
    rows = _label_groups(block_id, list(groups.values()))
    return _drop_identical_rows(block_id, rows)


def mesh_signature(block_id: str, state: str) -> tuple:
    """What the user can actually tell apart: the quads of the row's own state.

    Rows are grouped by *source* geometry and rotation, but two different sources can bake to the
    same picture (a low fence's east=true and west=true are the same rails turned a quarter and
    back). Listing both means the user sees two rows they cannot distinguish, so the second is
    merged into the first and its states ride along.
    """
    quads = build_block_mesh(block_id, state, assemble=True).get("quads") or []
    # 位置 + uv：壁画 artwork=0/1、硬币 stage、浆果串长度这些行骨架相同、贴图不同，
    # 只比位置会把它们并成一行，用户就再也选不到另一张画。
    out = []
    for quad in quads:
        pos = tuple(round(c, 2) for point in quad["pos"] for c in point)
        uv = tuple(round(c, 2) for pair in (quad.get("texel") or quad.get("uv") or []) for c in pair)
        out.append(pos + uv + (str(quad.get("texture") or quad.get("sprite") or ""),))
    # 贴图完全相同的两行也可能是"亮/灭"两种状态：火焰是元素的 light_emission 决定的，
    # 网格看不出来，图标合成层却按状态补火焰层。只比网格会把亮态那一行并掉。
    emission = []
    for model_id, _x, _y, _layer in blockstate_parts(block_id, state, cells=False):
        model = load_model(model_id)
        emission.extend(int(el.get("light_emission") or 0) for el in (model.get("elements") or []))
    return tuple(sorted(out)) + (tuple(sorted(emission)),)


def _rotated_points(points: list[tuple], quarter: int, centre: tuple[float, float]) -> list[tuple]:
    """Turn a mesh about its own centre by quarter turns; used to spot rotation-symmetric pieces."""
    import math

    angle = math.pi / 2 * quarter
    cos, sin = math.cos(angle), math.sin(angle)
    cx, cz = centre
    out = []
    for x, y, z, u, v, sprite in points:
        dx, dz = x - cx, z - cz
        out.append((round(cx + dx * cos + dz * sin, 2), y, round(cz - dx * sin + dz * cos, 2), u, v, sprite))
    return out


def mesh_canonical(block_id: str, state: str) -> tuple:
    """The row's mesh up to a quarter turn: a board's four facings are one look, a beehive's are four.

    Grouping by source geometry keeps every facing apart; merging back by exact quads keeps them
    apart too, because a 90° turn moves every number. What decides is whether the turned mesh
    lands on itself: symmetric pieces collapse to one row, an entrance hole or a slanted ladder
    does not.
    """
    quads = build_block_mesh(block_id, state, assemble=True).get("quads") or []
    if not quads:
        return ()
    points = []
    for quad in quads:
        uv = tuple(round(c, 2) for pair in (quad.get("texel") or quad.get("uv") or []) for c in pair)
        sprite = str(quad.get("texture") or quad.get("sprite") or "")
        for point in quad["pos"]:
            points.append((round(point[0], 2), round(point[1], 2), round(point[2], 2),
                           uv[0] if uv else 0.0, uv[1] if uv else 0.0, sprite))
    lo = [min(p[axis] for p in points) for axis in range(3)]
    hi = [max(p[axis] for p in points) for axis in range(3)]
    centre = ((lo[0] + hi[0]) / 2, (lo[2] + hi[2]) / 2)
    best = None
    for quarter in range(4):
        turned = tuple(sorted(_rotated_points(points, quarter, centre)))
        if best is None or turned < best:
            best = turned
    emission = []
    for model_id, _x, _y, _layer in blockstate_parts(block_id, state, cells=False):
        model = load_model(model_id)
        emission.extend(int(el.get("light_emission") or 0) for el in (model.get("elements") or []))
    return (best or ()) + (tuple(sorted(emission)),)


def _drop_identical_rows(block_id: str, rows: list[dict]) -> list[dict]:
    seen: dict[tuple, dict] = {}
    out: list[dict] = []
    for row in rows:
        state = row.get("state")
        if not state:
            out.append(row)
            continue
        try:
            signature = mesh_signature(block_id, state)
        except Exception:  # noqa: BLE001 - a row we cannot render is still worth showing
            out.append(row)
            continue
        if not signature:
            out.append(row)
            continue
        first = seen.get(signature)
        if first is None:
            seen[signature] = row
            out.append(row)
            continue
        first.setdefault("states", [])
        for other in row.get("states") or []:
            if other not in first["states"]:
                first["states"].append(other)
        first.setdefault("look_groups", {})
        for look, states in (row.get("look_groups") or {}).items():
            first["look_groups"].setdefault(look, []).extend(states)
    return out


def _cell_addressed_variants(block_id: str, parts: list) -> list[dict] | None:
    """Pieces that name their own block position through px/py: one variant per facing.

    The arch is nine blocks of one 3x3 piece. Every part condition carries px/py, so grouping by
    part model produced eight "variants" that differ only by which cell they describe - and the
    ones for a non-centre cell draw that cell s model, which sits lower than the piece. In game the
    block has four looks: its four facings. The rows are those four, each anchored on the centre
    cell, and the cell itself is a collision detail, not a look.
    """
    addressed = any("px" in props or "py" in props for props, _value in parts)
    if not addressed:
        return None
    groups: dict[str, dict] = {}
    for props, value in parts:
        entries = value if isinstance(value, list) else [value]
        facing = str(props.get("facing", "north"))
        centre = str(props.get("px", "")) in ("", "1") and str(props.get("py", "")) in ("", "0")
        state = ",".join(f"{name}={props[name]}" for name in sorted(props))
        group = groups.setdefault(facing, {"states": [], "centre": None})
        if state not in group["states"]:
            group["states"].append(state)
        for entry in entries:
            if not isinstance(entry, dict) or "model" not in entry:
                continue
            if centre and group["centre"] is None:
                group["centre"] = {"state": state, "model": entry["model"]}
    out = []
    for facing, group in sorted(groups.items()):
        centre = group["centre"]
        if centre is None:
            continue
        out.append({"state": centre["state"], "states": group["states"],
                    "changed": {"facing": facing}, "look_groups": {}})
    # px/py 是格地址，不该出现在行名里：这一支的行只有方向，取标签的第一段。
    labelled = _label_groups(block_id, out, skip={"px", "py"}) if out else []
    for entry in labelled:
        head = str(entry.get("label", "")).split(" · ")[0].strip()
        if head:
            entry["label"] = head
    return labelled or None


def _multipart_variants(block_id: str, parts: list) -> list[dict]:
    groups: dict[tuple, dict] = {}
    for props, value in parts:
        entries = value if isinstance(value, list) else [value]
        for entry in entries:
            if not isinstance(entry, dict) or "model" not in entry:
                continue
            # 同样按形状分组：硬币的 241 个模型只有 34 副骨架，其余是金属配色的贴图碎片。
            x = round(float(entry.get("x", 0)), 2)
            y = round(float(entry.get("y", 0)), 2)
            signature = (model_geometry(entry["model"]), x, y)
            look = (face_textures(entry["model"]), x, y)
            state = ",".join(f"{name}={props[name]}" for name in sorted(props))
            if signature in groups:
                groups[signature]["states"].append(state)
                groups[signature]["look_groups"].setdefault(look, []).append(state)
                continue
            groups[signature] = {"state": state, "states": [state], "changed": dict(props),
                                 "look_groups": {look: [state]}}
    return sorted(_label_groups(block_id, list(groups.values())),
                  key=lambda group: (group["label"], group["state"]))


def _label_groups(block_id: str, ordered: list, skip: set | None = None) -> list:
    import project_paths
    import variant_labels
    table = variant_labels.words(project_paths.ROOT)
    spec = variant_labels.spec_for(project_paths.ROOT, block_id)

    def label_of(entry: dict, keep_numbers: bool, skip: set | None = None) -> str:
        # 顺序固定：方块自己的规则 → 项目通用措辞 → name=value。反过来会让专属规则永远不生效。
        readable = variant_labels.generic_label(entry["states"], table, skip=skip)
        if not readable and not skip:
            readable = variant_labels.label_for(entry["states"], spec)
        if readable:
            return readable
        parts = []
        for name in sorted(entry["changed"]):
            values = sorted({variant_props(state).get(name, "") for state in entry["states"]})
            if name == "facing":
                continue
            if all(value.isdigit() for value in values) and not keep_numbers:
                continue
            parts.append(name + "=" + "/".join(values))
        return ",".join(parts) or "默认"

    # 行名不重复外观已经说过的属性：彩灯的行叫"吊顶"，level 交给外观选择器。
    def varying_of(entry: dict) -> set:
        look_groups = list((entry.get("look_groups") or {}).values())
        if len(look_groups) < 2:
            return set()
        reps = [{name: value for name, value in (part.partition("=")[::2]
                                                for part in (states[0] if states else "").split(",")) if name}
                for states in look_groups]
        return {name for name in (reps[0] if reps else {})
                if len({rep.get(name) for rep in reps}) > 1}

    skips = [varying_of(entry) for entry in ordered]
    base = [label_of(entry, keep_numbers=False, skip=skip) for entry, skip in zip(ordered, skips)]
    counts = {label: base.count(label) for label in set(base)}
    for entry, label, skip in zip(ordered, base, skips):
        entry["label"] = label_of(entry, keep_numbers=True, skip=skip) if counts[label] > 1 else label
        entry["count"] = len(entry["states"])
    seen: dict[str, int] = {}
    for entry in ordered:
        label = entry["label"]
        seen[label] = seen.get(label, 0) + 1
        if seen[label] > 1:
            entry["label"] = f"{label} · {seen[label]}"
    # 一行里的"另一种外观"：形状相同、面采的贴图不同（暗/亮、金/银/铜）。
    # 外观不参与分组长短，只决定这一行画哪一张；只有一种外观时不出选择器。
    for entry in ordered:
        varying = varying_of(entry)
        look_groups = list((entry.pop("look_groups", None) or {}).values())
        if len(look_groups) < 2:
            entry["looks"] = []
            continue
        # 只念"外观之间真正不同的属性"：彩灯两副外观只差 level，就不必重复 attach/mode。
        looks = []
        look_seen: dict[str, int] = {}
        for look_states in sorted(look_groups, key=lambda states: states[0]):
            label = variant_labels.generic_label(look_states, table, only=varying or None) or "外观"
            look_seen[label] = look_seen.get(label, 0) + 1
            if look_seen[label] > 1:
                label = f"{label} · {look_seen[label]}"
            looks.append({"state": look_states[0], "states": look_states, "label": label})
        entry["looks"] = looks
    return ordered


_BLOCKSTATE: dict[str, dict] = {}
_PARTS: dict[tuple, list] = {}


def blockstate(block_id: str) -> dict:
    """One blockstate file, parsed once: variants with pre-parsed props, plus multipart parts.

    The index asks every block for its shape groups; re-parsing 108 variant keys per state made the
    list take seconds. Props are parsed here, once per file.
    """
    name = block_id.split(":")[-1]
    if name in _BLOCKSTATE:
        return _BLOCKSTATE[name]
    path = project_paths.assets_root() / "blockstates" / f"{name}.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    variants = [(variant_props(key), value) for key, value in (data.get("variants") or {}).items()]
    multipart = []
    for part in data.get("multipart") or []:
        when = part.get("when") or {}
        # when 的值有三种写法：字符串、布尔、以及 "2|3|...|16" 这种多选。多选不是"不支持"，
        # 是原版的标准写法（glow_berry_basket 的 16 个长度共用一条条件）。丢掉它等于把一个
        # 真实存在的状态判成"blockstate 没这一条"。
        props = {prop: ("true" if value is True else "false" if value is False
                        else tuple(str(item) for item in value) if isinstance(value, list)
                        else str(value))
                 for prop, value in when.items()}
        multipart.append((props, part.get("apply")))
    entry = {"variants": variants, "multipart": multipart, "exists": bool(data)}
    _BLOCKSTATE[name] = entry
    return entry


def blockstate_parts(block_id: str, state: str | None = None,
                     cells: bool = True) -> list[tuple[str, float, float, float | None]]:
    """The parts the chosen state draws: variants pick one look, multipart picks every matching part.

    Multipart conditions are evaluated, not ignored: a coin pile lists 964 conditional parts covering
    every coin type, style and stage, and drawing them all put six piles on top of each other. The
    selected properties come from the state key when one is given, otherwise from one representative
    value per property.
    """
    cache_key = (block_id, state, cells)
    if cache_key in _PARTS:
        return _PARTS[cache_key]
    data = blockstate(block_id)
    raw: list[tuple[str, float, float, float | None]] = []

    def add(entry, props: dict) -> None:
        if isinstance(entry, list):
            for item in entry:
                add(item, props)
            return
        if not isinstance(entry, dict) or "model" not in entry:
            return
        layer = props.get("layer")
        raw.append((entry["model"], float(entry.get("x", 0)), float(entry.get("y", 0)),
                    float(layer) if layer not in (None, "") else None))

    variants = data["variants"]
    if variants:
        chosen: dict[str, str] | None = None
        if state:
            props = variant_props(state)
            # 先按状态的全部属性选（含格子属性）：告示板/衣橱/钢琴的变体是按格列的，
            # 忽略 layer/column/row 就把 27 个格子的模型同时画出来（一格 7 面变 216 面）。
            def matches_found(selection: dict[str, str]) -> bool:
                return any(all(props.get(name) in (None, wanted) for name, wanted in selection.items())
                           for props, _value in variants)

            chosen = dict(props) if (cells and matches_found(props)) else None
            if chosen is None and not cells:
                # 拼整件视图（cells=False）问的是"这个朝向的整件"，格子属性必须丢掉才配得上
                # 每一条按格列的变体；不丢就等于拿一个格子的状态去要整件，一条也对不上。
                without_cells = {name: value for name, value in props.items() if name not in CELL_PROPS}
                chosen = without_cells if matches_found(without_cells) else None
            if chosen is None:
                # 只有"变体键里根本没有格子属性"（一件家具一个模型）时才允许忽略格子再选一次。
                # 变体键里写了 layer/column/row 却对不上，说明这个状态在 blockstate 里没有条目：
                # 原版会给它 missing model，工具不能拿"某个差不多"的变体冒充它。
                keyed_by_cells = any(name in CELL_PROPS for props, _value in variants for name in props)
                if not keyed_by_cells:
                    without_cells = {name: value for name, value in props.items() if name not in CELL_PROPS}
                    chosen = without_cells if matches_found(without_cells) else None
        if chosen is None and state:
            # 状态给了却一条变体都对不上：原版给 missing model。画"整块的代表变体"是谎报。
            return []
        if chosen is None:
            chosen = representative_props([props for props, _value in variants])
        for props, value in variants:
            if all(props.get(name) in (None, wanted) for name, wanted in chosen.items()):
                add(value, props)
    elif data["multipart"]:
        chosen = None
        if state:
            # 状态点名了哪一格就画哪一格：这些方块的 multipart 条件本身带 layer/column/row，
            # 游戏对同一个状态只烤出那一格。cells=False 是"拼整件"视图：那时才故意忽略格子属性。
            props = variant_props(state)
            keyed_by_cells = any(name in CELL_PROPS for condition, _apply in data["multipart"] for name in condition)
            chosen = {name: value for name, value in props.items()
                      if (cells and keyed_by_cells) or name not in CELL_PROPS}
        if chosen is None and state and keyed_by_cells:
            return []
        if chosen is None:
            chosen = representative_multipart(data["multipart"])
        for props, value in data["multipart"]:
            if multipart_matches(props, chosen):
                add(value, props)
    # 同一模型在多条变体/朝向里重复出现，只保留一次。但朝向不能一律取原始那条：
    # 指定了状态时，那条状态自己的 y 旋转就是它该有的姿态（选“朝东”却画朝北，
    # 会让图上的模型和游戏里的形状对不上）；只有不指定状态（整件拼装）时才按 |y| 最小取。
    # 去重的键必须是"模型 + 旋转"：围栏的四条边用同一个侧板模型，只是 y 各不相同，
    # 按模型名去重会把东/南/西三条边并成一条（一格 22 面变 14 面）。
    picked: dict[tuple, tuple[str, float, float, float | None]] = {}
    for item in raw:
        model, x_deg, y_deg, layer = item
        key = (model, round(x_deg, 3) % 360, round(y_deg, 3) % 360)
        current = picked.get(key)
        if current is None:
            picked[key] = item
        elif not state and abs(y_deg) < abs(current[2]):
            picked[key] = item
    result = list(picked.values())
    _PARTS[cache_key] = result
    return result


def state_covered(block_id: str, state: str) -> bool:
    """Whether the blockstate actually has an entry for this state.

    A state the blockstate does not cover gets the missing model in game. That is a data defect in
    the assets, not a renderer difference, and the parity report has to be able to say so.
    """
    return bool(blockstate_parts(block_id, state))


def multipart_matches(props: dict, chosen: dict) -> bool:
    """Does a multipart condition apply, given one value per property?"""
    for name, value in props.items():
        wanted = chosen.get(name)
        if wanted is None:
            continue
        if isinstance(value, tuple):
            # 多选：任何一个对上都算命中
            if wanted not in value:
                return False
            continue
        alternatives = str(value).split("|")
        if wanted not in alternatives:
            return False
    return True


def representative_multipart(parts: list) -> dict:
    """One value per property so exactly the parts of one look match.

    Coin piles carry style, composition, stage, packed and pouch; refusing to choose means every
    combination matches and every model is drawn at once. The default look is the part with the most
    geometry -- a coin pile's stage 0 model is empty, so "first entry" would open a blank viewport.
    """
    best: dict | None = None
    best_size = -1
    unpacked = [props for props, _value in parts if props.get("packed") == "false"]
    for props, value in parts:
        # 钱堆有两种形态：散堆（packed=false）与打包（pouch）。默认看散堆，否则一开就是钱袋。
        if unpacked and props.get("packed") != "false":
            continue
        entries = value if isinstance(value, list) else [value]
        size = 0
        for entry in entries:
            if isinstance(entry, dict) and entry.get("model"):
                try:
                    size += len(load_model(entry["model"]).get("elements") or [])
                except Exception:
                    continue
        if size > best_size:
            best, best_size = dict(props), size
    if best is None:
        return {}
    chosen: dict[str, str] = {}
    for props, _value in parts:
        for name, value in props.items():
            if name in CELL_PROPS:
                continue        # 格子是同一件家具的不同部分，不是互斥选项：全部保留才会拼出整件
            chosen.setdefault(name, best.get(name, value))
    if any(props.get("facing") == "north" for props, _value in parts):
        chosen["facing"] = "north"
    return chosen






def part_bbox(elements: list) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
    lo = [1e9, 1e9, 1e9]
    hi = [-1e9, -1e9, -1e9]
    found = False
    for element in elements or []:
        origin = (element.get("rotation") or {}).get("origin") or (8, 8, 8)
        x0, y0, z0 = element.get("from", (0, 0, 0))
        x1, y1, z1 = element.get("to", (16, 16, 16))
        corners = [[x0, y0, z0], [x1, y0, z0], [x0, y1, z0], [x1, y1, z0],
                   [x0, y0, z1], [x1, y0, z1], [x0, y1, z1], [x1, y1, z1]]
        for point in rotate_corners(corners, element.get("rotation")):
            for i in range(3):
                lo[i] = min(lo[i], point[i])
                hi[i] = max(hi[i], point[i])
        found = True
    if not found:
        return None
    return (tuple(lo), tuple(hi))


def fits_one_cell(elements: list) -> bool:
    """True when the part is drawn inside its own 16x16x16 cell.

    This is a hint only: placement follows the model name's _l/_c/_r suffix, because a bulletin
    board's eaves legitimately stick out of their own cell while a wishing well is one absolute
    3x3x3 model that must not move at all.
    """
    box = part_bbox(elements)
    if box is None:
        return True
    lo, hi = box
    return all(lo[i] > -1.0 and hi[i] < 17.0 for i in range(3))


def obj_texture_ref(model: dict) -> str | None:
    """The one texture an OBJ's uv coordinates refer to.

    OBJ models declare a single diffuse texture (texture0); 'particle' is a separate sprite that
    only the break effect uses. Picking "any rect" from the atlas is how the record player ended up
    sampling the particle cell: every triangle mapped into a fully transparent tile, the shader
    discarded it, and the viewport showed nothing at all.
    """
    textures = model.get("textures") or {}
    for key, value in textures.items():
        if key == "particle":
            continue
        resolved = resolve_ref(textures, value) if isinstance(value, str) else None
        if resolved:
            return resolved
    return None


def obj_quads(model: dict, rects: dict, atlas_size: tuple[int, int]) -> list[dict]:
    """Parse the .obj a neoforge:obj model points at, as quads in block space."""
    if not model.get("loader") or not rects:
        return []
    source = model.get("model") or ""
    namespace, separator, relative = source.partition(":")
    if not separator:
        namespace, relative = project_paths.mod_id(), source
    path = ROOT / "src/main/resources/assets" / namespace / relative
    if not path.is_file():
        return []
    ref = obj_texture_ref(model)
    rect = rects.get(ref) if ref else None
    if rect is None:
        return []
    px, py, w, h = rect
    aw, ah = atlas_size
    verts: list[list[float]] = []
    uvs: list[list[float]] = []
    faces: list[list[tuple[int, int]]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "v" and len(parts) >= 4:
            verts.append([float(parts[1]), float(parts[2]), float(parts[3])])
        elif parts[0] == "vt" and len(parts) >= 3:
            uvs.append([float(parts[1]), float(parts[2])])
        elif parts[0] == "f" and len(parts) >= 3:
            corners = []
            for token in parts[1:]:
                bits = token.split("/")
                vi = int(bits[0]) - 1
                ti = int(bits[1]) - 1 if len(bits) > 1 and bits[1] else vi
                corners.append((vi, ti))
            faces.append(corners)
    if not verts:
        return []
    biggest = max(abs(value) for point in verts for value in point)
    scale = 16.0 if biggest <= 2.0 else 1.0
    quads = []
    for corners in faces:
        polygon = [corners[0], *corners[1:]]
        # 四边形原样出一块面：录放机的 .obj 全是 4 顶点面，三角化会变成 78 面变 156 面。
        triangles = [polygon] if len(polygon) == 4 else [polygon[index:index + 3]
                                                        for index in range(len(polygon) - 2)]
        for tri in triangles:
            # 坐标轴换算未定案：把 (x,y,z) 换成 (z,y,x) 只在前一个状态上凑巧对上，换一个状态
            # 全错。留声机仍按文件坐标画，见 design/collision-studio.md 的 OBJ 条目。
            positions = [[verts[vi][0] * scale, verts[vi][1] * scale, verts[vi][2] * scale]
                         for vi, _ti in tri]
            # v 要不要翻转由模型自己声明（neoforge:obj 的 flip_v）。默认不翻：录放机的贴图内容就在
            # vt 的低 v 一侧，无条件 1-v 会把采样点全推到空白区，三角面整个被 alpha 丢掉。
            flip_v = 1.0 if model.get("flip_v") else 0.0
            uv = [[(px + (uvs[ti][0] if ti < len(uvs) else 0.0) * w) / aw,
                   (py + ((flip_v + (1.0 - 2.0 * flip_v) * (uvs[ti][1] if ti < len(uvs) else 0.0))) * h) / ah]
                  for _vi, ti in tri]
            quads.append({"pos": positions, "uv": uv, "shade": 1.0,
                          "texture": ref, "rect": [px, py, w, h], "atlas": [aw, ah]})
    return quads



def parts_spec(block_id: str) -> dict | None:
    """方块实体渲染器的几何声明（artwork/index/renderer_parts.json）。

    "渲染器自己拼几何"是一类方块（浅桥木板、以后的桥/栏杆），不是一块。所以常量不写在代码里：
    数据源文件名、长度轴与车道轴、边板宽度、抬升高度、朝向→旋转角，都从这里读。
    """
    path = project_paths.ROOT / "artwork/index/renderer_parts.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return (data.get("blocks") or {}).get(block_id.split(":")[-1])


def parts_source(block_id: str) -> tuple[dict, dict, dict] | None:
    """元素表 + 车道→元素下标表 + 该方块的声明。两块数据都在 assets/<ns>/model_sources/ 下。"""
    spec = parts_spec(block_id)
    if not spec:
        return None
    base = project_paths.assets_root() / "model_sources"
    source = base / spec["source"]
    parts = base / spec["parts"]
    if not source.is_file() or not parts.is_file():
        return None
    return (json.loads(source.read_text(encoding="utf-8")),
            json.loads(parts.read_text(encoding="utf-8")), spec)


def _crop_element(block_id: str, element: dict, low: float, high: float) -> dict:
    """把元素沿长度轴裁到 [low, high]，uv 跟着按比例缩。

    Java 的 renderElement 接收 cropFromX/cropToX：底板在被边板盖住的那段要裁掉，否则两者在
    0..3 / 13..16 重叠加花。这里做同一件事：位置裁剪 + 该面 u 方向按比例取子段。
    """
    spec = parts_spec(block_id) or {}
    axis = {"x": 0, "y": 1, "z": 2}.get(spec.get("length", "x"), 0)
    uv_axis = {(0, f): 0 for f in ("north", "south", "up", "down")}
    low_v = [float(v) for v in (element.get("from") or [0, 0, 0])]
    high_v = [float(v) for v in (element.get("to") or [16, 16, 16])]
    span = high_v[axis] - low_v[axis]
    if span <= 1e-9:
        return element
    frac_from = min(max((low - low_v[axis]) / span, 0.0), 1.0)
    frac_to = min(max((high - low_v[axis]) / span, 0.0), 1.0)
    if frac_from <= 1e-9 and frac_to >= 1 - 1e-9:
        return element
    cropped = json.loads(json.dumps(element))
    cropped["from"][axis] = low
    cropped["to"][axis] = high
    for face, data in (cropped.get("faces") or {}).items():
        uv = data.get("uv")
        if not uv:
            continue
        # u 轴跟长度轴一致的面才裁：长度轴 x 时是 north/south/up/down；长度轴 z 时是 east/west/up/down。
        u_follows_length = (axis == 0 and face in ("north", "south", "up", "down")) or \
                           (axis == 2 and face in ("east", "west", "up", "down"))
        if not u_follows_length:
            continue
        u0, v0, u1, v1 = [float(v) for v in uv]
        data["uv"] = [u0 + (u1 - u0) * frac_from, v0,
                      u0 + (u1 - u0) * frac_to, v1]
    return cropped


def parts_model(block_id: str, state: str | None, neighbors: str = "isolated") -> dict | None:
    """按状态与"哪一端接了邻块"拼出几何。逐端判定：接了补延伸件，没接补边板。

    Java（BridgeDeckMesh.render）逐端算 showWestEdge/showEastEdge：接上的那端 base 铺到格子边、
    补延伸件、不画边板；没接的那端 base 让出 crop 宽度、补边板（钉子画在边板上）。
    相邻掩码不在 blockstate 里（ownsConnector 要读世界），由 neighbors 显式声明：
    isolated / left / right / both。
    """
    found = parts_source(block_id)
    if not found:
        return None
    source, parts, spec = found
    roles = spec.get("roles") or {}
    crop = float(spec.get("crop", 3))
    elements = source.get("elements") or []
    props = variant_props(state or "")
    try:
        lanes = int(props.get("lanes", "-1"))
    except ValueError:
        lanes = -1
    lanes_list = [lane for lane in parts.get("lanes") or []]
    if lanes >= 0:
        lanes_list = [lane for lane in lanes_list if lanes & (1 << int(lane.get("lane", 0)))]
    if not lanes_list:
        return None
    linked_left = neighbors in ("left", "both")
    linked_right = neighbors in ("right", "both")
    picked: list[dict] = []
    for lane in lanes_list:
        base_index = lane.get(roles.get("base", "base"))
        if not isinstance(base_index, int) or not 0 <= base_index < len(elements):
            continue
        base = elements[base_index]
        if linked_left and linked_right:
            picked.append(base)
        else:
            picked.append(_crop_element(block_id, base,
                                        0.0 if linked_left else crop,
                                        16.0 if linked_right else 16.0 - crop))
        ends = roles.get("end_pieces") or {}
        extends = roles.get("extensions") or {}
        for side, linked in (("west", linked_left), ("east", linked_right)):
            if linked:
                index = (lane.get(extends.get(side, "connectors")) or {}).get(side)
            else:
                index = (lane.get(ends.get(side, "edges")) or {}).get(side)
            if isinstance(index, int) and 0 <= index < len(elements):
                picked.append(elements[index])
    if not picked:
        return None
    if lanes >= 0:
        picked = _hide_lane_seams(picked, lanes)
    model = dict(source)
    model["elements"] = picked
    model["parts"] = len(picked)
    model["partsSource"] = True
    return model


def _hide_lane_seams(elements: list[dict], lanes: int) -> list[dict]:
    """相邻车道之间的那一面不画：连续板面上不该出现接缝。

    源模型里三条车道沿 z 排开（lane0 z0..5 / lane1 z5..11 / lane2 z11..16），
    所以车道 i 与 i+1 都被选中时，前者的 south 面、后者的 north 面要去掉。
    """
    seams = []
    for lane in range(3):
        if lanes & (1 << lane) and lanes & (1 << (lane + 1)):
            seams.append(lane)
    if not seams:
        return elements
    trimmed = []
    for element in elements:
        low = float((element.get("from") or [0, 0, 0])[2])
        high = float((element.get("to") or [16, 16, 16])[2])
        drop = set()
        for lane in seams:
            if abs(high - {0: 5.0, 1: 11.0, 2: 16.0}[lane]) < 1e-6 and (element.get("faces") or {}).get("south"):
                drop.add("south")
            if abs(low - {0: 0.0, 1: 5.0, 2: 11.0}[lane + 1]) < 1e-6 and (element.get("faces") or {}).get("north"):
                drop.add("north")
        if drop:
            copy = json.loads(json.dumps(element))
            for face in drop:
                copy["faces"].pop(face, None)
            trimmed.append(copy)
        else:
            trimmed.append(element)
    return trimmed


def build_block_mesh(block_id: str, state: str | None = None, assemble: bool = False,
                     anchor: tuple[int, int, int] = (0, 0, 0),
                     neighbors: str = "isolated") -> dict:
    """One state's geometry, as the game draws it.

    assemble=True is the studio's own view: it drops the cell properties from the state, picks the
    part for each cell and lays them out at their cell offsets, so a piano reads as one object
    instead of one sixth of it. That layout is *not* what the game draws for a state -- the parity
    gate compares against the game, so the default has to be the per-state truth.
    """
    # 这类方块没有格子，拼整件与逐状态是同一份几何；拼整件模式下也不能退回占位模型。
    sourced = parts_model(block_id, state, neighbors)
    if sourced is not None:
        loaded = [(f"{block_id}#parts", sourced,
                   int((sourced.get("rotation") or {}).get("x", 0)),
                   int((parts_spec(block_id) or {}).get("facing", {}).get(
                       variant_props(state or "").get("facing", ""), 0)))]
        refs: list[str] = []
        for _mid, model, _x, _y in loaded:
            for ref in element_refs(model.get("elements") or [], model.get("textures") or {}):
                if ref not in refs:
                    refs.append(ref)
        atlas, rects, atlas_size = atlas_for_refs(refs)
        quads: list[dict] = []
        for _mid, model, x_deg, y_deg in loaded:
            matrix = variant_matrix(x_deg, y_deg)
            # 源元素在 y -3..0（桥面贴方块底），而游戏里的盒子在 0..3：抬 3px 才对得上。
            produced = quads_for(model.get("elements") or [], model.get("textures") or {},
                                 rects, atlas_size, matrix, None)
            for quad in produced:
                quad["pos"] = [[p[0], p[1] + 3.0, p[2]] for p in quad["pos"]]
            quads.extend(produced)
        return {"model": f"{block_id}#parts", "quads": quads, "obj": [], "atlas": atlas,
                "atlasSize": atlas_size, "rects": rects, "parts": sourced.get("parts"),
                "partsSource": True, "textures": sourced.get("textures") or {}}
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
            # 格偏移以锚点为基准（DecorativeStructureBlock 的 anchor）：告示板的锚点是中间格，
            # 不减去它，模型整体比碰撞箱偏一格。
            offset = (offset[0] - anchor[1] * 16, offset[1] - anchor[0] * 16, offset[2] - anchor[2] * 16)
        if model.get("loader"):
            produced = obj_quads(model, rects, atlas_size)
            # OBJ 也要吃变体旋转与根变换：留声机的块状态同样带 y 旋转，跳过这两步会让整台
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
            # 不能用 bbox 判断——告示板的檐口本来就故意伸出自己那一格（z -1.7..17.7）。
            movable = assemble and cell_offset(model_id) is not None
            # 每格部件绕自己那一格的中心转（游戏里就是这样：每个方块各自转自己的模型），
            # 格与格之间的位置由下面的 offset 负责；offset 已经按变体转好了。
            produced = quads_for(elements, model.get("textures") or {}, rects, atlas_size, matrix,
                                 root_transform(model), origin=CELL_CENTER)
        if movable and matrix and any(offset):
            # 整件在转，格子也在转：位移要绕整件原点转一次，部件本身也必须绕同一个原点转。
            # 各转各的（部件绕自己那格的中心）等于给每格加了一次不同方向的平移——
            # 告示板朝东时部件就是那样散开的。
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


if __name__ == "__main__":
    raise SystemExit(main())
