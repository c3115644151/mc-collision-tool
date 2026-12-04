"""Sprite decoding cache and texture reference resolution for the preview."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Callable

from PIL import Image, ImageChops, ImageDraw

from engine.icons.gui_measure import apply_rotation, project_iso
from engine.icons.item_icon_proxy import rotate_for_display, rotate_relative_to_vanilla_gui

# 一次预览会重复采样同一张贴图上千次（拟合的每次残差都会整幅重渲染），
# 解码 PNG 占了约三分之一的耗时。按 (路径, mtime, 帧) 缓存解码结果。
_SPRITE_CACHE: dict[tuple, Image.Image | None] = {}


def load_sprite(path: Path, frame: int = 0) -> Image.Image | None:
    """Cached sprite load; callers get their own copy (they may tint/paste onto it)."""
    path = Path(path)
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return None
    key = (str(path), stamp, frame)
    if key in _SPRITE_CACHE:
        sprite = _SPRITE_CACHE[key]
        return sprite.copy() if sprite is not None else None
    sprite = _load_sprite_uncached(path, frame)
    _SPRITE_CACHE[key] = sprite
    return sprite.copy() if sprite is not None else None


def _load_sprite_uncached(path: Path, frame: int = 0) -> Image.Image | None:
    """Load a texture as one sprite frame.

An animated sprite ships as a vertical strip (a negative-size shell is 32x128 with four
    32x32 frames) whose height is the frame count times the frame height. Face UVs are
    measured against the frame, so sampling the whole strip stretched every face
    window four times too tall and the icon read as horizontal amber bands instead
    of a lit part. The frame height comes from the sprite's .mcmeta, falling back to the
    sprite width, which is the frame shape every strip sheet of this kind carries.
    """
    path = Path(path)
    if not path.is_file():
        return None
    try:
        sprite = Image.open(path).convert("RGBA")
    except Exception:
        return None
    meta_path = path.with_name(path.name + ".mcmeta")
    height = sprite.height
    if meta_path.is_file():
        try:
            animation = json.loads(meta_path.read_text(encoding="utf-8")).get("animation", {})
        except (OSError, json.JSONDecodeError):
            animation = {}
        declared = animation.get("height") or sprite.width
        if isinstance(declared, int) and 0 < declared < sprite.height:
            height = declared
    if height >= sprite.height:
        return sprite
    frames = sprite.height // height
    chosen = max(0, min(frame, frames - 1))
    return sprite.crop((0, chosen * height, sprite.width, (chosen + 1) * height))


# 精灵名（去掉命名空间与 block/ 前缀）才是"哪一张图"；vanilla 的水面就这三个。
WATER_SPRITES = {"water_still", "water_flow"}
PROJECT_ROOT = Path(__file__).resolve().parents[2]
_WATER_FILE_CACHE: dict[str, set[str]] = {}


def sprite_name(texture_ref: str) -> str:
    path = texture_ref.split(":", 1)[-1]
    return path.rsplit("/", 1)[-1]


def project_water_sprites() -> set[str]:
    """The project's own water sheets, read from artwork/index/water_textures.json."""
    path = PROJECT_ROOT / "artwork" / "index" / "water_textures.json"
    key = str(path)
    if key not in _WATER_FILE_CACHE:
        names = set()
        if path.is_file():
            import json
            data = json.loads(path.read_text(encoding="utf-8"))
            names = {sprite_name(name) for name in (data.get("textures") or [])}
        _WATER_FILE_CACHE[key] = names
    return _WATER_FILE_CACHE[key]


def tinted_water_sprite(texture: Image.Image | None, texture_ref: str | None) -> Image.Image | None:
    """Apply the vanilla biome water tint to a grey water sprite.

    Minecraft's water_still / flowing sprites are grey in the texture atlas and
    get their blue colour from a per-biome colour multiplier at render time.
    The offline preview has no biome, so without this the water in a barrel or
    well renders as a flat grey/white block instead of the blue players see in
    game. Use the overworld river/ocean water colour.
    """
    if texture is None or not texture_ref:
        return texture
    # 判据是"这张精灵是水面"，不是"名字里有 water"：木桶的桶板、轮子的轮辐
    # 都叫 water，按子串判会把它们整块染成蓝的。水面精灵名单是工程数据（artwork/index/
    # water_textures.json），缺省值就是三个已知的水面。
    if sprite_name(texture_ref) not in WATER_SPRITES | project_water_sprites():
        return texture
    # 0x3F76E4 is vanilla overworld water; keep the sprite's own luminance so
    # surface highlights/still-water shading survive the tint.
    tint = (0x3F, 0x76, 0xE4)
    src = list(texture.get_flattened_data())
    out = []
    for r, g, b, a in src:
        lum = (r + g + b) / 3.0 / 255.0
        out.append((int(tint[0] * lum), int(tint[1] * lum), int(tint[2] * lum), a))
    result = Image.new("RGBA", texture.size)
    result.putdata(out)
    return result


def resolve_texture_reference(model: dict, reference: str) -> str | None:
    textures = model.get("textures", {})
    visited = set()
    key = reference[1:] if reference.startswith("#") else reference
    while key in textures and key not in visited:
        visited.add(key)
        key = str(textures[key])
        if key.startswith("#"):
            key = key[1:]
        else:
            return key
    return None if key == "missing" else key
