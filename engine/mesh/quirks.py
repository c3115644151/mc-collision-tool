"""quirks layer of the mesh engine (see ARCHITECTURE.md)."""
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

from engine.mesh.files import load_model, resolve_ref
from engine.mesh.atlas import atlas_for_refs, element_refs
from engine.mesh.geometry import quads_for, rotate_corners, variant_matrix
from engine.mesh.states import state_models
def model_quirks(block_id: str) -> dict:
    """Report the model families that only render correctly when the special cases are kept.

    All three can combine in one asset: elements written with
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
            # 全错。OBJ 件仍按文件坐标画，见 design/collision-studio.md 的 OBJ 条目。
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
def plugin_mesh(block_id: str, state: str | None, options: dict) -> dict | None:
    """Project-declared geometry (geometry_plugin contract) turned into quads with the same
    atlas/uv/rotation rules as blockstate models, so quoting and painting stay in one place."""
    from engine import geometry_plugin
    spec = geometry_plugin.plugin_mesh(block_id, state, options)
    if not spec:
        return None
    elements = spec.get("elements") or []
    textures = spec.get("textures") or {}
    refs = element_refs(elements, textures)
    atlas, rects, atlas_size = atlas_for_refs(refs)
    matrix = variant_matrix(float(spec.get("x", 0)), float(spec.get("yaw", 0)))
    quads = quads_for(elements, textures, rects, atlas_size, matrix, None)
    lift = spec.get("lift") or [0, 0, 0]
    if any(lift):
        for quad in quads:
            quad["pos"] = [[p[0] + lift[0], p[1] + lift[1], p[2] + lift[2]] for p in quad["pos"]]
    return {"model": f"{block_id}#plugin", "quads": quads, "obj": [], "atlas": atlas,
            "atlasSize": atlas_size, "rects": rects, "textures": textures}
