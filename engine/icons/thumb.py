"""Item-icon thumbnails for the studio grid: the proxy already on disk, drawn at slot size."""
from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from typing import Any

from PIL import Image

from engine.icons.icon_overrides import effective_params, load_overrides
from engine.icons.item_icon_preview import SHADE_GAME, render_projected_icon
from engine.icons.item_icon_proxy import VANILLA_BLOCK_GUI
from engine.project import ROOT, assets_root, mod_id as detect_mod_id, resolve_texture

ASSETS = assets_root(detect_mod_id())
ICON_SIZE = 64          # render resolution; the editor shows 1x (16px) and zoomed
_THUMB_CACHE: dict[str, tuple[tuple[float, int], str]] = {}


def item_shade_strength(item_id: str, overrides: dict[str, Any] | None = None) -> float:
    """Shading strength for an item: its override, else the game-matching default (1.0)."""
    table = overrides if overrides is not None else load_overrides()
    auto = {"target_px": 15.7, "floor_anchor": False}
    return float(effective_params(item_id, auto, table)["shade_strength"])


def item_shade(item_id: str, overrides: dict[str, Any] | None = None) -> str:
    """Coarse label (game/flat) for an item's shading, kept for reports and the UI."""
    return "flat" if item_shade_strength(item_id, overrides) <= 0 else "game"


def png_bytes(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def render_thumb(item_id: str, shade_strength: float | None = None,
                 size: int = ICON_SIZE) -> str | None:
    """Render the fitted proxy already on disk (no fit pass); base64 PNG or None.

    size is the canvas pixel size (multiples of 16 = 4x per slot pixel). The grid
    can be dragged wide, so a fixed 64px canvas would be upscaled 8x and look soft;
    the page asks for 64 or 128 depending on the cell width.
    """
    path = ASSETS / "models/item_icons" / item_id / "variant_0.json"
    if not path.is_file():
        return None
    # 落盘 proxy 的贴图可能已经烘过明暗（gui_shade.py），再乘一次就是双重压暗。
    # 缩略图要显示"游戏里的样子"，所以默认按 1.0 渲染。
    strength = 1.0
    size = max(16, min(128, int(size)))
    stat = path.stat()
    # The shading strength changes the pixels but not the proxy file, so it belongs in
    # the cache key; keying on mtime alone would serve a stale-lit thumbnail.
    stamp = (stat.st_mtime_ns, stat.st_size, round(strength, 3), size)
    cached = _THUMB_CACHE.get(item_id)
    if cached and cached[0] == stamp:
        return cached[1]
    model = json.loads(path.read_text(encoding="utf-8"))
    resolver = lambda ref: resolve_texture(ROOT, ref)
    try:
        # Full 16px slot canvas, icon at its true in-slot proportion. No cropping:
        # each grid cell is one complete vanilla slot, exactly what the player sees.
        rotation = tuple(model.get("display", {}).get("gui", {}).get("rotation",
                                                                    VANILLA_BLOCK_GUI["rotation"]))
        image = render_projected_icon(model, resolver, size=size,
                                      gui_rotation=rotation,
                                      face_shade=SHADE_GAME)
    except Exception:
        return None
    data = base64.b64encode(png_bytes(image)).decode("ascii")
    _THUMB_CACHE[item_id] = (stamp, data)
    return data
