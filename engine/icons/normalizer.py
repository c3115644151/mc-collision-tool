#!/usr/bin/env python3
"""Build one-block GUI-only proxy models for every local mod item.

World/hand models are never edited. Each item definition selects its normalized
proxy only in GUI display context and falls back to its original model elsewhere.
Run without --apply to audit the planned resource changes first.

Every proxy carries exactly the display minecraft:block/block gives a vanilla
block item: rotation [30, 225, 0], no translation, scale 0.625. Icon placement is
therefore inherited from Minecraft instead of solved per item; the earlier
per-item fitter produced 108 distinct translations (one y offset reached 5.1, a
third of a slot) and 67 icons turned to their back face, which is what made icons
look crooked, oversized and occasionally invisible.
"""
from __future__ import annotations


import argparse
import json
import os
import shutil
import sys
import subprocess
import tempfile
import time
from copy import deepcopy
from pathlib import Path

from engine.config import resolve
from engine.project import overrides_root, resolve_texture
from engine.icons.icon_overrides import (apply_screen_offset, effective_params, yaw_gui_rotation,
                             load_overrides)
from engine.icons.shade import bake_proxy_textures, prune_unreferenced
from engine.icons.icon_layers import icon_layers, merge_models
from engine.icons.item_icon_proxy import (
    GUI_ICON_TARGET_PX,
    ITEM_ICON_MANIFEST,
    TRANSFORM_CARRIER_MODELS,
    VANILLA_BLOCK_GUI,
    bake_root_transform,
    collect_model_ids,
    fit_gui_projection,
    geometry_bounds,
    gui_icon_target_px,
    normalize_to_block,
    replace_gui_case_model_ids,
    replace_model_ids,
    unwrap_generated_gui_select,
    wrap_gui_only,
)
from engine.icons.item_icon_preview import visible_projected_measurements


def equivalent_brightness_factor(proxy: dict, resolver, strength: float) -> float:
    """把"面阴影强度"换算成一个整体亮度倍率。

    滑杆 1.0 = 游戏实测的面明暗；越小 = 阴影越弱 = **越亮**（1 - s·(1-f) 的插值语义）。
    贴图只能整体相乘，所以用两次渲染的可见像素亮度均值比作为等效因子；逐面差异保留
    引擎原来的样子，这是只能改贴图时最接近的近似。
    """
    if abs(float(strength) - 1.0) < 1e-3:
        return 1.0
    from engine.icons.item_icon_preview import render_projected_icon, shade_profile

    rotation = tuple(proxy.get("display", {}).get("gui", {}).get("rotation", (30, 225, 0)))
    palette = lambda image: [p for p in image.convert("RGBA").get_flattened_data() if p[3] > 128]
    def luma(image) -> float:
        pixels = palette(image)
        if not pixels:
            return 0.0
        return sum(0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2] for p in pixels) / len(pixels)

    game = render_projected_icon(proxy, resolver, size=64, gui_rotation=rotation,
                                 face_shade=shade_profile(None))
    tuned = render_projected_icon(proxy, resolver, size=64, gui_rotation=rotation,
                                  face_shade=shade_profile(None, float(strength)))
    base = luma(game)
    return round(luma(tuned) / base, 3) if base > 1e-6 else 1.0


def bake_root_sources(model_sources):
    """Bake translation-only root transforms before sizing and fitting.

    A root transform shifts the geometry when the model is baked, so the source box,
    the fit and the written proxy must all be measured after that shift; leaving the
    key in place also pushed element coordinates past Minecraft's [-16, 32] limit.
    """
    return [(referenced_id, source_id, bake_root_transform(model), path)
            for referenced_id, source_id, model, path in model_sources]


def mirror_path(root: Path, path: Path) -> None:
    """Copy one written resource into build/resources/main, keeping its path under assets/."""
    try:
        relative = path.resolve().relative_to((root / "src" / "main" / "resources").resolve())
    except ValueError:
        return
    target = root / "build" / "resources" / "main" / relative
    if target.is_file() and target.read_bytes() == path.read_bytes():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, target)


def write_json_atomic(path: Path, payload: object) -> None:
    """Write JSON so a concurrent reader never sees a half-written manifest.

    Two Gradle invocations can run the same producer task at once; a plain write_text truncates the
    file in place, so the loser of that race can leave a duplicated tail behind. Write beside the
    target and rename over it, then re-read to prove the bytes parse.
    """
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    handle, temp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name, suffix=".tmp")
    try:
        # 显式 newline="\n"：Windows 的 text 模式会把 \n 翻成 \r\n，而仓库存的是 LF，
        # 于是每次生成后 138 个 proxy 全部假脏（core.autocrlf=true 也不会替你消掉）。
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        for attempt in range(5):
            try:
                os.replace(temp_name, path)
                break
            except PermissionError:
                # Windows refuses the rename while a scanner or a sibling build still holds the
                # destination open; retry briefly, then fall back to an in-place write.
                if attempt == 4:
                    path.write_text(text, encoding="utf-8", newline="\n")
                    Path(temp_name).unlink(missing_ok=True)
                else:
                    time.sleep(0.2)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise
    json.loads(path.read_text(encoding="utf-8"))


def resolve_model(model_id: str, assets_root: Path, mod_id: str) -> Path | None:
    namespace, separator, relative = model_id.partition(":")
    if not separator:
        namespace, relative = mod_id, model_id
    if namespace != mod_id:
        return None
    return assets_root / "models" / f"{relative}.json"


def load_model_with_parent(path: Path, assets_root: Path, mod_id: str, visited=None) -> dict | None:
    """Resolve a model the way the game does, including what a parent still supplies.

    A child that declares elements is NOT self-contained: Minecraft keeps inheriting
    the parent's display transforms and, on NeoForge, its root "transform". Returning
    such a child early made the offline preview ignore a parent root transform that
    the game applies, so proxy icons carrying a block parent were drawn 16 units away
    from what the player actually sees.
    """
    visited = visited or set()
    path = path.resolve()
    if path in visited or not path.is_file():
        return None
    visited.add(path)
    model = json.loads(path.read_text(encoding="utf-8"))
    parent = model.get("parent")
    inherited = None
    if parent:
        parent_path = resolve_model(parent, assets_root, mod_id)
        if parent_path:
            inherited = load_model_with_parent(parent_path, assets_root, mod_id, visited)

    if inherited is None:
        return model if model.get("elements") else None

    merged = deepcopy(inherited)
    merged.update({key: value for key, value in model.items() if key not in ("textures", "display")})
    merged["elements"] = model.get("elements") or inherited.get("elements", [])
    merged["textures"] = {**inherited.get("textures", {}), **model.get("textures", {})}
    # ItemTransforms merge per context: the child's gui wins, the rest come from the parent.
    merged["display"] = {**inherited.get("display", {}), **model.get("display", {})}
    # A root transform is inherited whole; the child only overrides it by declaring one.
    if "transform" not in model and "transform" in inherited:
        merged["transform"] = inherited["transform"]
    return merged

def source_model_id(model_id: str, assets_root: Path, mod_id: str) -> str:
    """Unwrap a prior proxy so repeated normalization remains deterministic."""
    if not model_id.startswith(f"{mod_id}:item_icons/"):
        return model_id
    proxy_path = resolve_model(model_id, assets_root, mod_id)
    if proxy_path and proxy_path.is_file():
        proxy = json.loads(proxy_path.read_text(encoding="utf-8"))
        parent = proxy.get("parent")
        if isinstance(parent, str) and parent:
            return parent
    return model_id


def generated_gui_owned(model_node, mod_id: str) -> list[str]:
    """Return the proxy ids a rebuilt item definition actually shows in the GUI.

    An authored GUI case (art-directed front/back composite) keeps its own models,
    so the generator never owns that item and must not claim its proxies.
    """
    if not isinstance(model_node, dict) or model_node.get("type") != "minecraft:select" \
            or model_node.get("property") != "minecraft:display_context":
        return []
    gui_case = next((case for case in model_node.get("cases", [])
                     if case.get("when") in ("gui", ["gui"])), None)
    if gui_case is None:
        return []
    proxy_ids = [model_id for model_id in collect_model_ids(gui_case.get("model", {}))
                 if model_id not in TRANSFORM_CARRIER_MODELS]
    if not proxy_ids or not all(model_id.startswith(f"{mod_id}:item_icons/") for model_id in proxy_ids):
        return []
    return proxy_ids


def collect_model_sources(model_ids, assets_root: Path, mod_id: str) -> list:
    sources = []
    for referenced_id in model_ids:
        source_id = source_model_id(referenced_id, assets_root, mod_id)
        model_path = resolve_model(source_id, assets_root, mod_id)
        model = load_model_with_parent(model_path, assets_root, mod_id) if model_path else None
        if model and model.get("elements"):
            sources.append((referenced_id, source_id, model, model_path))
    return sources


def resolve_icon_sources(item_id: str, model_tree: dict, assets_root: Path, mod_id: str,
                         source_override: str | None = None):
    """解析 GUI 源 + 叠加图标合成层（按元素位置生成的火焰层）。

    两处（生成器与微调台）都走这一条路径，否则预览里没有火焰、落盘 proxy 有，
    又是一次"预览和游戏不一致"。
    """
    model_sources, status, model_ids = resolve_gui_sources(
        model_tree, assets_root, mod_id, source_override)
    if not model_sources:
        return model_sources, status, model_ids
    layers = icon_layers(item_id, model_sources[0][2], assets_root, mod_id)
    if layers:
        ref, source_id, primary, path = model_sources[0]
        composed = merge_models(primary, layers, prefix="layer")
        model_sources[0] = (ref, source_id, composed, path)
        status = f"{status}+icon_layers"
    return model_sources, status, model_ids


def resolve_gui_sources(model_tree: dict, assets_root: Path, mod_id: str,
                        source_override: str | None = None) -> tuple[list, str, list[str]]:
    """Sources the GUI icon is built from: (sources, status, model_ids used).

    One resolution order for both the generator and the tuner preview, so the
    preview cannot drift from the shipped proxy:

    1. the models the GUI case actually references;
    2. the item's fallback model, because a GUI case can point at this item's own
       proxy and unwrapping that proxy lands on a geometry-less template such as
       minecraft:block/block (a GUI-only model is one);
    3. an explicit source override;
    4. bake_root_sources applies the model's root transform, which the icon must
       show (three items were mismatching because this step was skipped).

    status is "ok" or the reason there is nothing to bake.
    """
    model = model_tree if isinstance(model_tree, dict) else {}
    if model.get("type") == "minecraft:select" and model.get("property") == "minecraft:display_context":
        gui_tree = next((case.get("model", {}) for case in model.get("cases", [])
                         if case.get("when") in ("gui", ["gui"])), {})
    else:
        gui_tree = model
    model_ids = collect_model_ids(gui_tree)
    sources = bake_root_sources(collect_model_sources(model_ids, assets_root, mod_id))
    if not sources:
        model_ids = list(dict.fromkeys(
            model_ids + collect_model_ids(model.get("fallback", {}))))
        sources = bake_root_sources(collect_model_sources(model_ids, assets_root, mod_id))
    if not sources:
        return [], "skipped_no_local_geometry", model_ids
    if source_override:
        model_ids = [source_override]
        sources = bake_root_sources(collect_model_sources(model_ids, assets_root, mod_id))
        if not sources:
            return [], "skipped_source_override", model_ids
    return sources, "ok", model_ids




if __name__ == "__main__":
    from engine.icons.normalize_run import main   # lazy: normalize_run imports this module

    raise SystemExit(main())
