#!/usr/bin/env python3
"""图标合成层：让"燃烧中"的一次性图标由底座 + 火焰拼出来。

世界里的火盆/烛台/吊灯是用 multipart 或独立火焰模型表现的（`candle_holder_flame`、
`stone_fire_pit_fire`），而物品图标只取一个 GUI 模型，于是默认图标看起来是熄灭的。
这不是美术缺失（火焰模型都在，贴图也是动画的），只是"图标该拼哪几层"从未被表达出来。

这里用一张显式表说明：谁要加哪一层；吊灯没有独立火焰模型，就按它的蜡烛元素位置生成
与烛台同形的火焰四边形（贴图沿用 `candle_flame`）。
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Iterable

from project_paths import mod_id

# 规则在 artwork/index/icon_layers.json（项目数据），这里只解释它：
#   {"block": {"append": ["block/xxx_flame"], "generator": "chandelier"}}
# "append" 是通用的"把另一个模型叠进图标"；"generator" 是少数真要程序化生成的钩子。
RULES_PATH = ("artwork", "index", "icon_layers.json")
GENERATORS = {}


def _rules(root: Path) -> dict:
    path = Path(root).joinpath(*RULES_PATH)
    try:
        return (json.loads(path.read_text(encoding="utf-8")).get("blocks") or {})
    except (OSError, json.JSONDecodeError):
        return {}

CHANDELIER_FLAME_TEXTURE = f"{mod_id()}:block/candle_flame"

# 火焰贴图是为世界里的发光渲染画的，颜色偏暗（实测 candle_flame 主色约 (96,64,0)），
# 直接拿来画 16px 图标会读成"熄灭了"。图标层单独烘一份提亮的副本（只影响图标，
# 世界模型用的还是原贴图）。2.4 是让暗橙进入"像火"的亮度区间所需的最小倍数。
# 火焰贴图是为世界里的发光渲染画的：颜色偏暗且偏绿（candle_flame 的实心像素集中在
# (96,64,0)/(96,96,32)），直接放大成图标会读成"熄灭了"。图标层单独烘一份"火焰色"副本：
# 红色抬得比绿蓝多，把暗橙/橄榄推到橙黄区间；只影响图标，世界模型仍用原贴图。
LIT_GAIN = (2.6, 1.7, 1.1)
LIT_SUFFIX = "_gui_lit"


def brighten_lit_texture(assets_root: Path, ref: str, mod_id: str) -> str:
    """为图标层烘一份提亮副本；返回新引用（原名不变则说明没写成）。"""
    from PIL import Image
    import shutil

    if ":" not in ref:
        return ref
    namespace, _, path = ref.partition(":")
    if namespace != mod_id:
        return ref
    source = assets_root / "textures" / f"{path}.png"
    if not source.is_file():
        return ref
    dest = assets_root / "textures" / f"{path}{LIT_SUFFIX}.png"
    if not dest.is_file() or dest.stat().st_mtime_ns < source.stat().st_mtime_ns:
        sprite = Image.open(source).convert("RGBA")
        lookup = [[min(255, int(round(value * gain))) for value in range(256)]
                  for gain in LIT_GAIN]
        red, green, blue, alpha = sprite.split()
        Image.merge("RGBA", (red.point(lookup[0]), green.point(lookup[1]),
                             blue.point(lookup[2]), alpha)).save(dest, format="PNG")
        meta = source.with_name(source.name + ".mcmeta")
        if meta.is_file():
            shutil.copyfile(meta, dest.with_name(dest.name + ".mcmeta"))
    return f"{namespace}:{path}{LIT_SUFFIX}"


def _load_model(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def merge_models(base: dict, layer: dict, prefix: str) -> dict:
    """把 layer 的纹理与元素并入 base，返回新模型（纹理键加前缀避免碰撞）。"""
    merged = copy.deepcopy(base)
    merged.setdefault("elements", [])
    textures = merged.setdefault("textures", {})
    rename: dict[str, str] = {}
    for key, ref in (layer.get("textures") or {}).items():
        if key == "particle":
            continue
        new_key = f"{prefix}_{key}" if key in textures or not key.startswith(prefix) else key
        while new_key in textures and textures[new_key] != ref:
            new_key += "_"
        textures[new_key] = ref
        rename[key] = new_key
    for element in layer.get("elements") or []:
        clone = copy.deepcopy(element)
        # 火焰类模型常用"零厚度"交叉面（from.x == to.x）。原版渲染器能画，离线投影按
        # 体积求法线与 z-buffer，会把它们当退化面丢掉——图标因此看不到火。给零轴补一点点
        # 厚度（0.05 单位，远小于一个纹素），既能投影又不改观感。
        for axis in range(3):
            if clone["from"][axis] == clone["to"][axis]:
                clone["from"][axis] = round(clone["from"][axis] - 0.025, 4)
                clone["to"][axis] = round(clone["to"][axis] + 0.025, 4)
        # 火焰层是自发光元素：按 1.0 的面明暗渲染（世界模型也是 shade:false），
        # 否则 0.40 的侧面压暗会把亮黄色火焰画成暗橄榄绿，图标读起来就是"熄灭"。
        clone["shade"] = False
        faces = clone.get("faces") or {}
        for name in list(faces):
            face = faces[name]
            if not isinstance(face, dict):
                continue
            texture = face.get("texture")
            if isinstance(texture, str) and texture.startswith("#"):
                key = texture[1:]
                if key in rename:
                    face["texture"] = "#" + rename[key]
            # 火焰模型常用"零宽 uv 窗口"（如 [3,0,3,4]）来隐藏平面元素的侧面：
            # 原版把它画成一条线，离线采样会得到空列、整片消失。合成图标时直接丢掉这些面。
            uv = face.get("uv")
            if isinstance(uv, list) and len(uv) == 4 and (uv[2] <= uv[0] or uv[3] <= uv[1]):
                faces.pop(name, None)
        # 平面元素只留下一侧时，从相机看不到那一侧（背面剔除）。火焰必须双面可见，
        # 所以给保留下来的面补一个朝向相反的同 uv 面（原版靠六个面里成对的定义达到同样效果）。
        opposite = {"north": "south", "south": "north", "east": "west",
                    "west": "east", "up": "down", "down": "up"}
        for name in list(faces):
            twin = opposite.get(name)
            if twin and twin not in faces:
                faces[twin] = copy.deepcopy(faces[name])
        merged["elements"].append(clone)
    return merged


def chandelier_flames(chandelier: dict, texture: str = CHANDELIER_FLAME_TEXTURE) -> dict | None:
    """按蜡烛元素位置生成火焰四边形（与烛台同形：每个蜡烛两片交叉面）。"""
    candles = []
    for element in chandelier.get("elements") or []:
        start, end = element.get("from"), element.get("to")
        if not start or not end:
            continue
        size = (end[0] - start[0], end[1] - start[1], end[2] - start[2])
        if size[0] > 2.2 or size[2] > 2.2 or size[1] < 1.5:
            continue
        faces = element.get("faces") or {}
        textures = {str(face.get("texture")) for face in faces.values() if isinstance(face, dict)}
        if "#14" not in textures:  # 蜡烛用的就是这张贴图
            continue
        if end[1] > 0:  # 只取悬在下方的那一圈
            continue
        centre = ((start[0] + end[0]) / 2, (start[2] + end[2]) / 2)
        candles.append((centre, end[1]))
    if not candles:
        return None
    flames = {"textures": {"flame": texture}, "elements": []}
    for (cx, cz), top in candles:
        height = 4.0
        width = 1.0
        base = round(top, 4)
        for axis in (0, 1):
            if axis == 0:
                start = [cx - width, base, cz]
                end = [cx + width, base + height, cz]
            else:
                start = [cx, base, cz - width]
                end = [cx, base + height, cz + width]
            flames["elements"].append({
                "from": start, "to": end,
                "faces": {name: {"texture": "#flame", "uv": [0, 0, 4, 8]}
                          for name in ("north", "south", "east", "west")},
            })
    return flames


GENERATORS["chandelier"] = chandelier_flames


def project_root() -> Path:
    """规则住在工程根的 artwork/index 下，不随 asset 根一起搬家。"""
    from project_paths import ROOT
    return ROOT


def icon_layers(item_id: str, base_model: dict, assets_root: Path,
                mod_id: str) -> dict | None:
    """返回要追加的合成模型（已合并好各层），没有则 None。

    火焰层的贴图会换成提亮副本（`*_gui_lit.png`），只影响图标。
    """
    rule = _rules(project_root()) .get(item_id) or {}
    composed: dict | None = None
    for index, relative in enumerate(rule.get("append") or []):
        layer = _load_model(assets_root / "models" / f"{relative}.json")
        if not layer:
            continue
        composed = composed or {"textures": {}, "elements": []}
        composed = merge_models(composed, layer, prefix=f"x{index}")
    generator = GENERATORS.get(rule.get("generator") or "")
    if generator:
        built = generator(base_model)
        if built:
            composed = merge_models(composed or {"textures": {}, "elements": []}, built, prefix="flame")
    return composed
