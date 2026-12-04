"""files layer of the mesh engine (see ARCHITECTURE.md)."""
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

from engine.mesh.constants import _MODEL_CACHE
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
    # （负尺寸壳件的纸笼就是 32x128 里排了四行纹理），裁掉第一帧会把整张图压成一块实色。
    return frame_zero(image) if meta.is_file() else image
