#!/usr/bin/env python3
"""One readable index of every block and item a person can tune.

The tuners used to key their lists on whatever file happened to exist: collision artifacts are named
after source models, icon proxies after items, so the sidebar showed 39 rows for 91 blocks and the
labels were file stems. This script joins the three sources of truth once -- blockstates, the lang
files and the override tables -- and writes a single index the pages can read.

    python -m mcmodel index-blocks [--out build/index/blocks.json]

Output: {"blocks": [...], "items": [...], "stats": {...}}. Nothing here is authored: rerun it.
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))


import argparse
import json
import re
from pathlib import Path

from engine import project as project_paths

RESOURCES = project_paths.ROOT / "src" / "main" / "resources"
GENERATED = project_paths.ROOT / "src" / "generated" / "resources"
LANGS = ("zh_cn", "en_us")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def lang_table(locale: str) -> dict:
    for base in (GENERATED, RESOURCES):
        path = base / "assets" / project_paths.mod_id() / "lang" / f"{locale}.json"
        if path.is_file():
            return read_json(path)
    return {}


def _is_obj_model(model_id: str) -> bool:
    """True when the model file declares a custom loader (an .obj instead of elements)."""
    path = _model_path(model_id)
    if not path or not path.is_file():
        return False
    try:
        return bool(read_json(path).get("loader"))
    except (OSError, ValueError):
        return False


def model_ids(blockstate: dict) -> list[str]:
    """Every model a blockstate can show, in first-seen order."""
    found: list[str] = []
    for entry in (blockstate.get("variants") or {}).values():
        for item in entry if isinstance(entry, list) else [entry]:
            model = item.get("model") if isinstance(item, dict) else None
            if model and model not in found:
                found.append(model)
    for part in blockstate.get("multipart") or []:
        apply = part.get("apply")
        for item in apply if isinstance(apply, list) else [apply]:
            model = item.get("model") if isinstance(item, dict) else None
            if model and model not in found:
                found.append(model)
    return found


def _model_path(model_id: str) -> Path:
    namespace, _, relative = model_id.partition(":")
    if not _:
        namespace, relative = project_paths.mod_id(), model_id
    return project_paths.assets_root() / "models" / f"{relative}.json"


def _has_elements(path: Path) -> bool:
    try:
        return bool(read_json(path).get("elements"))
    except (OSError, ValueError):
        return False


def creative_block_ids() -> set[str]:
    """Block ids the player can actually pick out of the creative tab.

    The tab lists item constants in order; the items registry maps each constant to the id it registers.
    Anything registered but not listed there is an internal part (multiblock cells, probes, the
    variants the build script drives) and does not belong in a list a person scans.
    """
    items_path = project_paths.java_source("items")
    tab_path = project_paths.java_source("tabs")
    if items_path is None or tab_path is None:
        return set()
    constant_to_id: dict[str, str] = {}
    for match in re.finditer(r'DeferredItem<[^>]+>\s+(\w+)\s*=\s*ITEMS\.(registerSimpleBlockItem|registerBlockItem|register)\(',
                             items_path.read_text(encoding="utf-8")):
        name, call = match.group(1), match.group(2)
        tail = items_path.read_text(encoding="utf-8")[match.end():match.end() + 120]
        id_match = re.match(r'\s*"([a-z0-9_]+)"', tail)
        if id_match and call != "register" or (id_match and call == "register"):
            constant_to_id[name] = id_match.group(1)
    listed = set()
    for match in re.finditer(r'output\.accept\(\s*\w+\.(\w+)\.get\(\)\s*\)',
                             tab_path.read_text(encoding="utf-8")):
        block_id = constant_to_id.get(match.group(1))
        if block_id:
            listed.add(block_id)
    return listed


def internal_blocks() -> set[str]:
    """Blocks a person should not see in the main list, declared by the project, not guessed.

    A heuristic ("no item id", "id ends with _helper") cannot tell a structural helper from a pile
    of coins that an item places. So the project states it once, in a file the tool only reads:
    artwork/index/internal_blocks.json  {"ids": ["<internal-part>", ...], "notes": {...}}
    """
    path = project_paths.ROOT / "artwork/index/internal_blocks.json"
    if not path.is_file():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return set(data.get("ids") or [])


def entity_parts() -> dict[str, str]:
    """Geometry a block entity renderer draws, which no blockstate model can contain.

    The studio reads blockstate models only, so a renderer-drawn part (glass, a water surface) is
    simply absent there. That is not a rendering bug and must not be reported as one: the project
    states which blocks have such parts and what draws them, and the panel says it out loud.
    artwork/index/entity_render_parts.json  {"blocks": {"<block>": "<renderer note>"}}
    """
    path = project_paths.ROOT / "artwork/index/entity_render_parts.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {key: value for key, value in (data.get("blocks") or {}).items() if isinstance(value, str)}


def registered_blocks() -> set[str]:
    """Ids the game actually registers, taken from the runtime dump's own key list.

    A blockstate file that no block answers to is leftover art, not a block: the studio should not
    offer a modelling workspace for something the game cannot place. The dump is the authority
    because it was produced by the running game, not by a naming convention.
    """
    path = project_paths.ROOT / "build/index/shapes_runtime.json"
    if not path.is_file():
        return set()
    try:
        keys = json.loads(path.read_text(encoding="utf-8")).get("blocks") or {}
    except (OSError, ValueError):
        return set()
    return {key.split(":", 1)[1] for key in keys if key.startswith(f"{project_paths.mod_id()}:")}


_SHAPES_CACHE: tuple[int, dict] | None = None


def shipped_shapes() -> dict[str, dict]:
    """Whatever game_shapes.py read out of the Java sources, keyed by block id.

    Called a dozen times per payload (one per cell/anchor), and the file is ~2 MB;
    重新解读一次就是 100 ms 级别，按 mtime 缓存。
    """
    global _SHAPES_CACHE
    path = project_paths.ROOT / "build/index/shapes.json"
    if not path.is_file():
        return {}
    stamp = path.stat().st_mtime_ns
    if _SHAPES_CACHE and _SHAPES_CACHE[0] == stamp:
        return _SHAPES_CACHE[1]
    try:
        blocks = json.loads(path.read_text(encoding="utf-8")).get("blocks") or {}
    except (OSError, ValueError):
        return {}
    _SHAPES_CACHE = (stamp, blocks)
    return blocks


def collect() -> dict:
    assets = project_paths.assets_root()
    mod = project_paths.mod_id()
    lang = {locale: lang_table(locale) for locale in LANGS}
    overrides = {}
    path = project_paths.collision_overrides()
    if path.is_file():
        overrides = read_json(path)
    artifacts = project_paths.ROOT / "build" / "collision"
    creative = creative_block_ids()
    shipped = shipped_shapes()
    registered = registered_blocks()
    internal_ids = internal_blocks()
    parts = entity_parts()

    item_ids = {path.stem for path in (assets / "items").glob("*.json")}
    placements_path = project_paths.ROOT / "artwork" / "index" / "item_placements.json"
    placements = read_json(placements_path).get("placements") if placements_path.is_file() else {}
    by_block: dict[str, list] = {}
    for item_id, entry in (placements or {}).items():
        by_block.setdefault(entry.get("block"), []).append({
            "item": item_id,
            "state": entry.get("state") or "",
            "names": entry.get("names") or {},
        })
    blocks = []
    for state_path in sorted((assets / "blockstates").glob("*.json")):
        block_id = state_path.stem
        artifact = artifacts / f"{block_id}.json"
        cells = boxes = None
        if artifact.is_file():
            data = read_json(artifact)
            cells = sorted(data.get("cells") or {})
            boxes = sum(len(v) for v in (data.get("cells") or {}).values())
        names = {}
        for locale, table in lang.items():
            value = table.get(f"block.{mod}.{block_id}")
            if value:
                names[locale] = value
        models = model_ids(read_json(state_path))
        icon = None
        if (assets / "models" / "item_icons" / block_id / "variant_0.json").is_file():
            icon = block_id
        elif any(_is_obj_model(m) for m in models):
            # 图标代理只给 JSON 方块模型做；OBJ 没有代理，缩略图改由网格光栅化补（/api/thumb）。
            icon = block_id
        # A block whose models all inherit vanilla geometry carries no elements on disk: it can be
        # listed and previewed by proxy, but there is nothing to solve, so say so instead of failing
        # later when someone presses the solve button.
        solvable = any(_has_elements(_model_path(m)) for m in models)
        shape = shipped.get(block_id)
        # 玩家拿不到的东西不该占正式列表的位置：没有物品形态就没人能放下来，带 _helper 的是
        # 别的方块的组成部分（水井的水面、多方块的格）。这类行不删，标成 internal 收在第三档。
        internal = block_id in internal_ids
        orphan = bool(registered) and block_id not in registered
        blocks.append({
            "id": block_id,
            "names": names,
            "playerFacing": (block_id in creative if creative else bool(names)) and not internal and not orphan,
            "internal": internal,
            "orphan": orphan,
            "shipped": None if not shape else {
                "boxes": len(shape.get("boxes") or []),
                "layers": len(shape.get("layers") or []),
                "kind": ("layers" if shape.get("layers") else
                         "unresolved" if shape.get("unresolved") else
                         "approx" if shape.get("approx") else
                         "default" if shape.get("default") else "const"),
            },
            "solvable": solvable,
            "models": models,
            "icon_item": icon,
            "entity_parts": parts.get(block_id, ""),
            "artifact": str(artifact.relative_to(project_paths.ROOT)).replace("\\", "/") if artifact.is_file() else None,
            "cells": cells,
            "boxes": boxes,
            "overridden": len((overrides.get(block_id) or {}).get("cells") or {}),
            # 一个方块可以被多种物品放下（几种钱币共用一个方块，靠状态区分）。
            # 索引记下来，列表能按物品名搜到、变体行能标出是哪种钱币。
            "placements": by_block.get(block_id) or [],
        })

    items = []
    for item_path in sorted((assets / "items").glob("*.json")):
        item_id = item_path.stem
        names = {}
        for locale, table in lang.items():
            value = table.get(f"item.{mod}.{item_id}") or table.get(f"block.{mod}.{item_id}")
            if value:
                names[locale] = value
        proxy = assets / "models" / "item_icons" / item_id / "variant_0.json"
        items.append({
            "id": item_id,
            "names": names,
            "icon": bool(proxy.is_file()),
            "block": (placements.get(item_id) or {}).get("block") or next(
                (b["id"] for b in blocks if b["id"] == item_id), None),
            "block_state": (placements.get(item_id) or {}).get("state"),
            "placement_names": (placements.get(item_id) or {}).get("names") or {},
        })

    stats = {
        "blocks": len(blocks),
        "blocksSolvable": sum(1 for b in blocks if b["solvable"]),
        "blocksPlayerFacing": sum(1 for b in blocks if b["playerFacing"]),
        "blocksInternal": sum(1 for b in blocks if b["internal"]),
        "blocksOrphan": sum(1 for b in blocks if b["orphan"]),
        "blocksWithShippedShape": sum(1 for b in blocks if b["shipped"]),
        "blocksWithName": sum(1 for b in blocks if b["names"]),
        "blocksWithArtifact": sum(1 for b in blocks if b["artifact"]),
        "blocksWithIcon": sum(1 for b in blocks if b["icon_item"]),
        "items": len(items),
        "itemsWithIcon": sum(1 for i in items if i["icon"]),
    }
    return {"blocks": blocks, "items": items, "stats": stats}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=project_paths.ROOT / "build" / "index" / "blocks.json")
    args = parser.parse_args()
    index = collect()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"index: {args.out}")
    print("  " + ", ".join(f"{k}={v}" for k, v in index["stats"].items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())