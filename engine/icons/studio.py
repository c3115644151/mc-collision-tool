"""The icon studio's engine half: item list, override table, preview and regeneration."""
from __future__ import annotations

import base64
import json
import re
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from PIL import Image

from engine import config as config_module
from engine import project as project_paths
from engine.config import resolve
from engine.project import assets_root, mod_id as detect_mod_id
from engine.icons import ids as icon_ids, normalizer, shade, thumb
from engine.icons.normalizer import collect_model_ids, resolve_icon_sources, resolve_texture
from engine.icons.icon_overrides import (FIELDS, apply_screen_offset, effective_params, load_overrides,
                                         save_overrides, yaw_gui_rotation)
from engine.icons.item_icon_preview import (SHADE_GAME, render_projected_icon, shade_profile,
                                            visible_projected_measurements)
from engine.icons.item_icon_proxy import (VANILLA_BLOCK_GUI, fit_gui_projection, geometry_bounds,
                                          gui_icon_target_px, normalize_to_block)
from engine.icons.panel import png_response


ROOT = project_paths.ROOT

CONFIG = resolve({"root": str(ROOT)})

MOD_ID = CONFIG.get("mod_id") or detect_mod_id()

ASSETS = assets_root(MOD_ID)

ITEMS_DIR = ASSETS / "items"

ZOOM = 8

ICON_SIZE = 64  # render resolution; editor displays 1x (16px) and zoomed

GEOMETRY_FIELDS = frozenset(FIELDS) - {"note"}

_SOURCE_CACHE: dict[tuple, tuple] = {}

_CACHE_LOCK = threading.Lock()

def registered_item_ids() -> set[str]:
    """Ids the creative tab offers; internal render parts are excluded.

    The item registry also declares component items (render parts, panel pieces, ...) that the player
    can never hold, so the tab
    is the real inventory-item set.
    """
    return set(icon_ids.official_items(ROOT))

def item_ids() -> list[str]:
    """Registered items that have a generated GUI proxy, in creative-tab order.

    The order is the tab's (tools/deploy/item_ids.py reads the "// == NN" sections in
    the creative tab), so the tuner grid reads like the creative inventory instead
    of an alphabetical dump; a duplicate or a dropped id would show up as a mismatch
    between this list and the tab.
    """
    registered = registered_item_ids()
    ids = []
    for path in sorted(ITEMS_DIR.glob("*.json")):
        if path.stem not in registered:
            continue
        definition = json.loads(path.read_text(encoding="utf-8"))
        model = definition.get("model", {})
        if not isinstance(model, dict) or model.get("type") != "minecraft:select":
            continue
        if model.get("property") != "minecraft:display_context":
            continue
        gui = next((c.get("model") for c in model.get("cases", [])
                    if c.get("when") in ("gui", ["gui"])), None)
        if gui is None:
            continue
        proxies = [m for m in collect_model_ids(gui) if f"{MOD_ID}:item_icons/" in m]
        if proxies:
            ids.append(path.stem)
    order = {item_id: index for index, item_id in enumerate(icon_ids.official_items(ROOT))}
    return sorted(ids, key=lambda item_id: (order.get(item_id, len(order)), item_id))

def apply_override_payload(previous: dict[str, dict], payload: dict) -> tuple[dict, str, str | None]:
    """把一次 POST 落成新的覆盖表：(状态, 模式, 错误)。

    默认是逐项增量（set/remove）：页面里那份内存副本可能是几小时前加载的，整份回写会把
    这期间别人存的调参抹掉——那正是"调了一堆东西，保存后大部分被重置"的成因。
    items 整份替换只留给快照还原这类工具。
    """
    if "set" in payload or "remove" in payload:
        updates = payload.get("set") or {}
        removals = payload.get("remove") or []
        if not isinstance(updates, dict) or not isinstance(removals, list):
            return previous, "merge", "expected {set: {...}, remove: [...]}"
        merged = dict(previous)
        merged.update(updates)
        for item_id in removals:
            merged.pop(item_id, None)
        return merged, "merge", None
    items = payload.get("items")
    if not isinstance(items, dict):
        return previous, "replace", "expected {set, remove} or {items: {...}}"
    return items, "replace", None

def geometry_changes(overrides: dict[str, dict], previous: dict[str, dict]) -> tuple[list[str], list[str]]:
    """(改了几何的, 被删掉 override 的) 两类 item —— 两类都要重生成 proxy。

    删除 override 同样是一次几何变化：proxy 不会自己回到默认。漏掉 removed 时
    "保存 → 重置"后左栏格子停在调过的样子，和预览、游戏都对不上。
    """
    def geom(fields: dict) -> dict:
        return {k: v for k, v in fields.items() if k in GEOMETRY_FIELDS}
    stale = [i for i, fields in overrides.items() if geom(fields) != geom(previous.get(i, {}))]
    removed = [i for i in previous if i not in overrides]
    return stale, removed

def regenerate_item(item_id: str) -> bool:
    """Run the generator for one item so a saved override reaches its proxy."""
    import os
    import subprocess
    result = subprocess.run(
        [sys.executable, str(Path(normalizer.__file__)), "--apply", "--items", item_id],
        cwd=ROOT, capture_output=True, text=True,
        env=dict(os.environ, PYTHONPATH=str(ROOT)))
    return result.returncode == 0

def cached_sources(item_id: str, definition: dict, source_override: str | None):
    """(sources, status, ids, bounds, normalized) —— 按 item 定义 mtime 缓存。"""
    item_path = ITEMS_DIR / f"{item_id}.json"
    key = (item_id, source_override or "", item_path.stat().st_mtime_ns)
    with _CACHE_LOCK:
        hit = _SOURCE_CACHE.get(key)
    if hit is not None:
        return hit
    sources, status, ids = resolve_icon_sources(
        item_id, definition.get("model", {}), ASSETS, MOD_ID, source_override)
    value: tuple = (sources, status, ids, None, None)
    if sources:
        bounds = geometry_bounds({"elements": [e for _r, _s, m, _p in sources for e in m.get("elements", [])]})
        normalized = normalize_to_block(sources[0][2], target_size=16.0,
                                        reference_bounds=bounds) if bounds else None
        value = (sources, status, ids, bounds, normalized)
    with _CACHE_LOCK:
        _SOURCE_CACHE[key] = value
    return value

def auto_params(item_id: str) -> dict[str, Any]:
    """Recompute the generator's automatic params for an item (no overrides)."""
    definition = json.loads((ITEMS_DIR / f"{item_id}.json").read_text(encoding="utf-8"))
    sources, _status, _ids, bounds, _normalized = cached_sources(item_id, definition, None)
    if not sources or bounds is None:
        return {"target_px": 15.7, "floor_anchor": False, "source": None}
    longest = max(bounds[i + 3] - bounds[i] for i in range(3))
    return {"target_px": gui_icon_target_px(longest), "floor_anchor": False, "source": None}

def render_icon(item_id: str, candidate: dict[str, Any]) -> tuple[Image.Image, dict[str, Any]]:  # noqa: C901
    """Render one item's GUI icon with candidate override fields applied.

    Mirrors normalize_item_icons.main's fit pipeline exactly, then applies the
    override fields in the same order. Returns (image, measurement report).
    """
    definition = json.loads((ITEMS_DIR / f"{item_id}.json").read_text(encoding="utf-8"))
    # 与生成器同一条解析路径（含 fallback 与根变换烘焙）：预览和落盘 proxy 不能有两套几何。
    source_override = candidate.get("source") or None
    sources, status, _ids, bounds, normalized = cached_sources(item_id, definition, source_override)
    if not sources:
        raise ValueError(f"{item_id}: {status} (source override {source_override or 'none'})")
    if bounds is None or normalized is None:
        raise ValueError(f"{item_id}: no geometry bounds")
    auto = auto_params(item_id)
    params = effective_params(item_id, auto, {item_id: candidate})
    target_px = params["target_px"]
    scale_factor = params["yaw"]

    resolver = lambda ref: resolve_texture(ROOT, ref)

    # First variant is the icon; multi-state items are handled by the generator's
    # own proxy layout, which the tuner shows as its first (fallback) state.
    _ref, _source, _source_model, _path = sources[0]
    # fit/offset 内部都 deepcopy 输入，这里可以直接共用缓存里的归一化结果。
    proxy = normalized["model"]
    # 额外朝向 = 相机旋转，几何原样（几何旋转会把轴对齐 box 拆坏）。
    gui_rotation = yaw_gui_rotation(scale_factor, (VANILLA_BLOCK_GUI["rotation"]))
    centred = fit_gui_projection(proxy, resolver, target_px=target_px, floor_anchor=False,
                                 gui_rotation=gui_rotation)
    if not centred:
        raise ValueError(f"{item_id}: fit failed")
    proj_h = centred["fit_projected_size"][1]
    floor_anchor = proj_h < 15.7 * 0.95
    anchor = candidate.get("anchor", "auto")
    if anchor == "floor":
        floor_anchor = True
    elif anchor == "center":
        floor_anchor = False
    fitted = centred
    if floor_anchor:
        f2 = fit_gui_projection(proxy, resolver, target_px=target_px, floor_anchor=True,
                                gui_rotation=gui_rotation)
        if f2:
            fitted = f2
    proxy = fitted["model"]
    ox, oy = params["offset_x"], params["offset_y"]
    if ox or oy:
        shifted = apply_screen_offset(proxy, resolver, ox, oy, VANILLA_BLOCK_GUI["scale"][0],
                                      gui_rotation=gui_rotation)
        if shifted is not None:
            proxy = shifted
    proxy["parent"] = _source

    measured = visible_projected_measurements(proxy, resolver, pixels_per_unit=16)
    strength = params["shade_strength"]
    # 滑杆语义仍是"面阴影强弱"（1.0 = 游戏实测，越小越亮）：预览按插值渲染，
    # 落盘时再换算成等效整体亮度烘进贴图（gui_shade.py）。两者因此只差近似误差。
    image = render_projected_icon(proxy, resolver, size=ICON_SIZE,
                                  gui_rotation=tuple(gui_rotation),
                                  face_shade=shade_profile(None, strength))
    report = {"item": item_id, "target_px": target_px, "floor_anchor": floor_anchor,
              "yaw": scale_factor, "gui_rotation": list(gui_rotation),
              "offset_x": ox, "offset_y": oy,
              "shade": params["shade"], "shade_strength": strength,
              "source_override": source_override, "effective": params,
              # 前端控件要显示"游戏内实际值"，而自动值和 override 值必须分开给：
              # 只把合成后的 effective 给出去，界面上就分不清哪些数是用户调过的。
              "auto": {"target_px": round(float(auto["target_px"]), 3),
                       "floor_anchor": bool(auto["floor_anchor"])},
              "anchor": candidate.get("anchor", "auto"),
              "bounds": [round(v, 3) for v in measured["bounds"]] if measured else None}
    return image, report

def render_preview(item_id: str, candidate: dict[str, Any] | None = None):
    """预览入口：不给候选就按游戏内的值出图（已保存的 override，否则生成器的自动值）。

    前端"默认状态"必须等于游戏里的样子；只有真正动过的字段才作为候选传进来。
    早先前端把全局 15.7px 当默认值回传，茶杯这类小物件在预览里被撑成一整格。
    """
    if candidate is None:
        candidate = load_overrides().get(item_id, {})
    return render_icon(item_id, candidate)
