#!/usr/bin/env python3
"""把"明暗强度"烘进 GUI 专用贴图。

游戏给了物品图标固定的面明暗（实测 north/south 0.40、east 0.65、up 1.00），那份亮度由引擎
施加，模型 JSON 改不动：ItemFeatureRenderer 只设 lightCoords 与 tint 颜色，不读
materialInfo().shade()，所以元素上的 `shade:false` 对图标无效。

唯一能带进游戏的是贴图本身：按强度把 proxy 引用的贴图复制一份、RGB 乘上倍率，再让 proxy 的
textures 指向副本。强度 1.00 = 不生成副本，仓库保持原样。
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from PIL import Image

PCT_MIN = 0
PCT_MAX = 150
SUFFIX = "_gui_s"


def shade_pct(strength: float) -> int:
    """强度 → 百分比整数；夹在 0..150，四舍五入到 1%。"""
    return max(PCT_MIN, min(PCT_MAX, int(round(float(strength) * 100))))


def shaded_ref(ref: str, pct: int) -> str:
    namespace, _, path = ref.partition(":")
    return f"{namespace}:{path}{SUFFIX}{pct}"


def write_shaded_png(source: Path, dest: Path, pct: int) -> None:
    """RGB 乘 pct/100，alpha 原样。用 RGBA 输出，避免调色板贴图被量化。"""
    sprite = Image.open(source).convert("RGBA")
    factor = pct / 100.0
    lookup = [min(255, max(0, int(round(value * factor)))) for value in range(256)]
    red, green, blue, alpha = sprite.split()
    shaded = Image.merge("RGBA", (red.point(lookup), green.point(lookup),
                                  blue.point(lookup), alpha))
    dest.parent.mkdir(parents=True, exist_ok=True)
    shaded.save(dest, format="PNG")


def bake_proxy_textures(proxy: dict, assets_root: Path, mod_id: str, strength: float) -> list[str]:
    """改写 proxy 的 textures 指向烘焙副本，返回写出的文件（相对 assets_root）。"""
    pct = shade_pct(strength)
    if pct == 100:
        return []
    textures = proxy.get("textures") or {}
    written: list[str] = []
    for key, ref in list(textures.items()):
        if not isinstance(ref, str) or ref.startswith("#") or ":" not in ref:
            continue
        namespace, _, path = ref.partition(":")
        if namespace != mod_id:
            continue
        source = assets_root / "textures" / f"{path}.png"
        if not source.is_file():
            continue
        dest = assets_root / "textures" / f"{path}{SUFFIX}{pct}.png"
        if not dest.is_file() or dest.stat().st_mtime_ns < source.stat().st_mtime_ns:
            write_shaded_png(source, dest, pct)
        # 动画贴图是竖条：帧高写在 .mcmeta 里。副本必须带上同一份 mcmeta，
        # 否则贴图会被当成一帧整图，UV 窗口错位、图标尺寸跟着变。
        meta = source.with_name(source.name + ".mcmeta")
        if meta.is_file():
            shutil.copyfile(meta, dest.with_name(dest.name + ".mcmeta"))
        elif dest.with_name(dest.name + ".mcmeta").is_file():
            dest.with_name(dest.name + ".mcmeta").unlink()
        textures[key] = shaded_ref(ref, pct)
        written.append(f"textures/{path}{SUFFIX}{pct}.png")
    return written

def prune_unreferenced(assets_root: Path) -> list[str]:
    """删掉没有任何 proxy 引用的 _gui_s 副本。

    强度改过之后文件名会变（s80 → s118），旧副本不清理就会在仓库里越攒越多，
    而且看起来像"这些贴图还在用"。
    """
    models_root = assets_root / "models" / "item_icons"
    referenced: set[Path] = set()
    for proxy_path in models_root.rglob("variant_*.json"):
        try:
            model = json.loads(proxy_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for ref in (model.get("textures") or {}).values():
            match = re.search(r"^[a-z0-9_]+:([\w/.-]+_gui_s\d{1,3})$", str(ref))
            if match:
                referenced.add((assets_root / "textures" / f"{match.group(1)}.png").resolve())
    removed: list[str] = []
    for path in (assets_root / "textures").rglob("*_gui_s*"):
        if path.suffix == ".mcmeta":
            continue
        if path.resolve() not in referenced:
            meta = path.with_name(path.name + ".mcmeta")
            for stray in (path, meta):
                if stray.is_file():
                    stray.unlink()
                    removed.append(str(stray))
    return removed
