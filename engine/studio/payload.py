"""Collision payloads: the block list, one block, and the edits that write overrides."""
from __future__ import annotations

import json
from pathlib import Path

from engine import project as project_paths
from engine.project import ROOT
from engine.studio import artifacts, paths, views
from engine.studio.artifacts import artifact_names, artifact_path, load_artifact
from engine.studio.cells import without_cell_props
from engine.studio.pieces import _row_for, shape_variants_for
from engine.studio.views import views_payload
from engine.studio.cache import cached, invalidate_cache
from engine.studio.cells import anchor_triple, cell_offsets, drawn_cells, _variant_rotation
from engine.studio.pieces import (_labelled_variants, apply_state, blockstate_stamp, default_state, piece_cells, piece_game_cells, piece_overlay, resolve_state, shipped_cells, variant_label)
from engine.collision.apply import boxes_are_sane, diff_game, load_overrides, resolve
from engine.collision.apply import game_cells
from engine.collision.generate import to_java
from urllib.parse import quote

from engine import geometry_plugin
from engine.studio.pieces import _quirks
import engine.mesh as block_mesh
import base64
from engine.mesh.api import atlas_png, atlas_png_for_block, build_block_mesh, build_mesh
from engine.mesh.states import variant_props, variant_states
from engine.studio import uv_probe
from engine.studio.index import shipped_shapes
_THUMBS: dict[str, bytes | None] = {}
_MESHES: dict[tuple[str, float], dict] = {}

INDEX = ROOT / "build" / "index" / "blocks.json"
def index_blocks() -> dict[str, dict]:
    """The block index the page lists from: id, names, icon, artifact state.

    Written by index-blocks (engine/studio/index.py). Absent (fresh clone, test fixture) => {} and the list falls
    back to artifacts alone, which is what the tests pin.
    """
    ensure_index()
    if not INDEX.is_file():
        return {}
    try:
        data = json.loads(INDEX.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return {entry["id"]: entry for entry in data.get("blocks", [])}
def _index_inputs() -> list[Path]:
    assets = project_paths.assets_root()
    inputs = [project_paths.ROOT / "build/index/shapes.json"]
    inputs.append(assets / "blockstates")
    artwork = project_paths.ROOT / "artwork/index"
    inputs.extend(artwork.glob("*.json"))
    return inputs
def ensure_index() -> bool:
    """Rebuild the block index when its inputs are newer than it.

    索引是生成物，却决定列表上的"游戏内碰撞"标签。形状转储、blockstate 更新后不重建，
    已经修好的方块会被标成"未求解"（黑白地板 2 就是这么被误报的）。
    """
    if not INDEX.is_file():
        stale = True
    else:
        index_time = INDEX.stat().st_mtime
        stale = False
        for path in _index_inputs():
            if not path.exists():
                continue
            newest = path.stat().st_mtime if path.is_file() else max(
                (child.stat().st_mtime for child in path.glob("*.json")), default=0)
            if newest > index_time:
                stale = True
                break
    if not stale:
        return False
    from engine.studio import index as block_index
    data = block_index.collect()
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    INDEX.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return True
def model_file(model_id: str) -> Path | None:
    namespace, _, relative = model_id.partition(":")
    if not _:
        namespace, relative = project_paths.mod_id(), model_id
    return ROOT / "src/main/resources/assets" / namespace / "models" / f"{relative}.json"
def solvable_model(entry: dict) -> tuple[str, Path] | None:
    """First model of the block that carries its own elements (vanilla parents are not on disk)."""
    for model_id in entry.get("models") or []:
        path = model_file(model_id)
        if path and path.is_file() and json.loads(path.read_text(encoding="utf-8")).get("elements"):
            return model_id, path
    return None
def thumb_png(item_id: str) -> bytes | None:
    """The item's own GUI icon, rendered through the generator's camera (not a second opinion).

    A piece with no fitted proxy on disk -- an OBJ model never gets one, the icon
    pipeline only fits JSON cuboid models -- falls back to rasterising the same mesh the viewport
    draws, so the list and the 3D view cannot disagree.
    """
    if item_id in _THUMBS:
        return _THUMBS[item_id]
    from engine.icons.thumb import render_thumb  # heavy import, only needed for thumbnails
    encoded = render_thumb(item_id, size=64)
    data = base64.b64decode(encoded) if encoded else None
    if data is None:
        block = next((name for name, entry in index_blocks().items()
                      if entry.get("icon_item") == item_id), None) or (
            item_id if index_blocks().get(item_id) else None)
        if block:
            # 只有放置形态、没有物品形态的方块也要有缩略图：直接用视口那份网格。
            from engine.icons.mesh_icon import render_mesh_icon
            data = render_mesh_icon(block, 64)
    _THUMBS[item_id] = data
    return data
def atlas_png_for(name: str, state: str | None = None) -> bytes | None:
    data = atlas_png_for_block(name, state)
    if data is not None:
        return data
    entry = index_blocks().get(name) or {}
    picked = solvable_model(entry) if entry else None
    if not picked:
        return None
    return atlas_png(picked[0])
def mesh_payload(name: str, state: str | None = None, assemble: bool = False,
                 options: dict | None = None) -> dict:
    state = resolve_state(name, state) or default_state(name)
    """The whole piece, assembled from every part the blockstate can show.

    One model file is not the block: a multi-cell piece is six per-cell models, a wide one can be
    twenty-seven, and drawing only the first one is exactly why those pieces looked like a
    single floating plank. Cell models are placed at their own cell offset, so the mesh lines up
    with the collision boxes the inspector lifts by the same offset.
    """
    entry = index_blocks().get(name) or {}
    if (entry.get("entity_parts") and len(block_mesh.variant_states(name)) <= 1
            and not geometry_plugin.describe(name)):
        # 实体渲染件这类方块：blockstate 只有一个物品图标占位，真正铺出来的分件由方块实体渲染器画。
        # 画占位模型会把"一格长的本体 + 两侧延伸"挤成一坨，比不画更误导。
        return {"name": name, "state": state, "quads": [], "obj": [], "atlas": None,
                "entityOnly": True, "entityParts": entry["entity_parts"]}
    stamp = blockstate_stamp(name)
    options = dict(options or {})
    cached = _MESHES.get((name, state, assemble, tuple(sorted(options.items())), stamp))
    if cached is None:
        cached = build_block_mesh(name, without_cell_props(state) if assemble else state, assemble,
                              anchor_triple(name) if assemble else (0, 0, 0), options)
        if not cached.get("quads") and not cached.get("obj"):
            # A blockstate we cannot assemble (missing file, or an all-parent model chain): fall
            # back to the single model that does carry elements, and say so instead of failing.
            picked = solvable_model(entry) if entry else None
            if not picked:
                for model_id in entry.get("models") or []:
                    path = model_file(model_id)
                    if not path or not path.is_file():
                        continue
                    data = json.loads(path.read_text(encoding="utf-8"))
                    if data.get("loader"):
                        return {"name": name, "model": model_id, "quads": [], "obj": True,
                                "loader": data.get("loader"), "atlas": None,
                                "artifact": artifact_path(name).is_file()}
                return {"error": f"{name}: no model with its own elements"}
            cached = build_mesh(picked[0])
        _MESHES[(name, state, assemble, tuple(sorted(options.items())), stamp)] = cached
    return {"name": name, "model": cached["model"], "state": state, "assemble": assemble,
            "options": geometry_plugin.describe(name).get("options") or [],
            "pluginNote": geometry_plugin.describe(name).get("note") or "",
            "quads": cached["quads"],
            "twoSided": cached.get("twoSided"),
            "parts": cached.get("parts"), "partsSource": bool(cached.get("partsSource")),
            "obj": bool(cached.get("obj")),
            "loader": cached.get("loader"),
# 贴图必须跟这份 mesh 是同一份：不同状态用到的贴图集合可以不同（例如液体有无会换贴图），
            # 少了 state，uv 会按另一张图集归一化，采样就落到空白或纸片上。
            "atlas": (f"/api/atlas?name={quote(name)}&state={quote(state or '')}&v={int(stamp)}"),
            "artifact": artifact_path(name).is_file()}
def block_payload(name: str, state: str | None = None) -> dict:
    state = resolve_state(name, state) or default_state(name)
    states = [s for s in variant_states(name) if variant_props(s).get("facing", "north") == "north"] \
        or variant_states(name)
    # 页面给的可能是变体标签（"默认"/"朝东"），不是属性串。拿标签去做格分组会让朝向、格子全部
    # 落空（床的盒子因此散在模型外面）；先换成该行自己的代表状态。
    if state and "=" not in str(state):
        for group in shape_variants_for(name):
            if group.get("label") == state or state in (group.get("states") or []):
                state = group.get("state") or state
                break
    if state is None and states:
        state = states[0]
    placements = (index_blocks().get(name) or {}).get("placements") or []
    game = shipped_cells(name, state)
    if game:
        entry_index = index_blocks().get(name) or {}
        shape = shipped_shapes().get(name) or {}
        cells, entry = apply_state(name, game, state)
        # multipart 的方块没有真正的逐状态（variant_states 只有「默认」），把那个伪状态传进去
        # 会让候选过滤器空转；按 None 走，piece_cells 自己从 multipart 条件里取格。
        piece, owners = piece_cells(name, state)
        cells = piece or cells
        # 游戏自己有形状的方块也一样要报差异：覆盖是叠在游戏那份之上的，叠出不同就是"没落地"。
        # 但多格件的每一格属于它自己的状态：拿当前状态的单格读数去比其余格，会把"游戏 0 盒"
        # 报成没落地（多格件 7 格里有 6 格这样被误报）。
        game_diff = diff_game(cells, piece_game_cells(name, cells, owners, state), state)
        return {
            "name": name,
            "model": (entry_index.get("models") or [""])[0],
            "res": 16,
            "state": state,
            "states": states,
            "variants": _labelled_variants(name, placements),
            "placements": placements,
            "entityParts": entry_index.get("entity_parts") or "",
            "cells": cells,
            "cellStates": owners,
            "anchor": list(anchor_triple(name)),
        # 盒子的本地坐标跟着变体一起转：页面按这个矩阵把 (格偏移 + 盒子) 转到世界系。
        "matrix": _variant_rotation(name, state),
        "cellOffsets": cell_offsets(name, state, cells),
        "cellDrawn": drawn_cells(name, state, cells),
            "piece": piece_overlay(name, state),
            "default": {key: [list(b) for b in boxes] for key, boxes in game.items()},
            "overridden": sorted((entry.get("cells") or {}).keys()),
            "note": entry.get("note", ""),
            "java": {cell: to_java(boxes) for cell, boxes in cells.items()},
            "views": [],
            "problems": [],
            "gameDiff": game_diff,
            "gameKnown": True,
            "source": "game",
            "shapeKind": ("layers" if shape.get("layers") else "approx" if shape.get("approx") else
                          "default" if shape.get("default") else "const"),
        }
    artifact = load_artifact(name)
    base, problems = resolve(artifact, name, load_overrides(paths.OVERRIDES))
    cells, entry = apply_state(name, base, state)
    game = game_cells(name, state)
    game_diff = diff_game(cells, game, state)
    return {
        "name": name,
        "model": artifact["model"],
        "res": artifact.get("res"),
        "state": state,
        "states": states,
        "variants": _labelled_variants(name, placements),
        "placements": placements,
        "entityParts": (index_blocks().get(name) or {}).get("entity_parts") or "",
        "cells": cells,
        "piece": piece_overlay(name, state),
        "default": {key: [list(b) for b in boxes] for key, boxes in artifact.get("cells", {}).items()},
        "overridden": sorted((entry.get("cells") or {}).keys()),
        "note": entry.get("note", ""),
        "java": {cell: to_java(boxes) for cell, boxes in cells.items()},
        "views": views_payload(name, artifact, cells),
        "problems": problems,
        "gameDiff": game_diff,
        "gameKnown": bool(game),
        "source": "artifact",
        "shapeKind": None,
    }
def blocks_payload() -> dict:
    overrides = load_overrides(paths.OVERRIDES)
    index = index_blocks()
    rows = []
    seen = set()
    for name, entry in sorted(index.items()):
        rows.append(cached(("row", name), lambda name=name, entry=entry: _row_for(name, entry, overrides)))
        seen.add(name)
    for name in artifact_names():
        if name in seen:
            continue
        try:
            artifact = load_artifact(name)
            cells = artifact.get("cells", {})
            rows.append({"name": name, "title": name, "names": {}, "cells": len(cells),
                         "boxes": sum(len(v) for v in cells.values()),
                         "model": Path(artifact["model"]).name,
                         "overridden": len((overrides.get(name) or {}).get("cells") or {}),
                         "status": "artifact", "kind": "source", "solvable": False})
        except Exception as error:  # a half-written artifact must not take the list down
            rows.append({"name": name, "title": name, "error": str(error), "kind": "source", "solvable": False})
    return {"blocks": rows, "sources": [str(p.relative_to(paths.SOURCES)) for p in sorted(paths.SOURCES.rglob("*.bbmodel"))],
            "stats": {"withArtifact": sum(1 for r in rows if r.get("status") == "artifact"),
                      "blocks": sum(1 for r in rows if r.get("kind") == "block"),
                      "solvable": sum(1 for r in rows if r.get("kind") == "block" and r.get("solvable")),
                      "sources": sum(1 for r in rows if r.get("kind") == "source")}}
def write_overrides(overrides: dict) -> Path:
    paths.OVERRIDES.parent.mkdir(parents=True, exist_ok=True)
    paths.OVERRIDES.write_text(json.dumps(overrides, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                         encoding="utf-8", newline="\n")
    return paths.OVERRIDES
def save_cell(block: str, cell: str, boxes: list, note: str | None = None,
              state: str | None = None) -> dict:
    game = shipped_cells(block, state)
    known = set(game or {})
    if not known:
        try:
            known = set(load_artifact(block).get("cells", {}))
        except (FileNotFoundError, json.JSONDecodeError):
            known = set()
    if known and cell not in known:
        return {"error": f"cell {cell!r} is not in {block}: {sorted(known)}"}
    problems = boxes_are_sane(boxes)
    if problems:
        return {"error": "; ".join(problems)}
    overrides = load_overrides(paths.OVERRIDES)
    block_entry = overrides.setdefault(block, {})
    if state:
        entry = block_entry.setdefault("variants", {}).setdefault(state, {"cells": {}})
    else:
        entry = block_entry
    entry.setdefault("cells", {})[cell] = [list(box) for box in boxes]
    if note is not None:
        entry["note"] = note
    write_overrides(overrides)
    invalidate_cache(block)
    return {"saved": str(paths.OVERRIDES), "block": block, "cell": cell, "state": state}
def reset_cell(block: str, cell: str | None, state: str | None = None) -> dict:
    overrides = load_overrides(paths.OVERRIDES)
    if block not in overrides:
        return {"removed": False}
    block_entry = overrides[block]
    if state:
        target = (block_entry.get("variants") or {}).get(state) or {}
    else:
        target = block_entry
    if cell:
        (target.get("cells") or {}).pop(cell, None)
        if not target.get("cells") and state:
            (block_entry.get("variants") or {}).pop(state, None)
        elif not target.get("cells") and not block_entry.get("variants"):
            overrides.pop(block)
    elif state:
        (block_entry.get("variants") or {}).pop(state, None)
    else:
        overrides.pop(block)
    if block in overrides and not any(overrides[block].get(key) for key in ("cells", "variants")):
        overrides.pop(block)
    write_overrides(overrides)
    invalidate_cache(block)
    return {"removed": True, "block": block, "cell": cell, "state": state}


def uv_payload(name: str, threshold: float = 0.2) -> dict:
    """Where each face of this block's own model samples the texture (uv_probe).

    "This face is white" is a question about the asset until the uv says otherwise; the studio
    answers it with numbers instead of a screenshot argument.
    """
    entry = index_blocks().get(name) or {}
    models = entry.get("models") or []
    if not models:
        artifact = load_artifact(name)
        models = [artifact.get("model") or ""]
    for model_id in models:
        if not model_id:
            continue
        try:
            report = uv_probe.probe(model_id, threshold)
        except Exception as error:  # a broken model must not take the inspector down
            return {"name": name, "model": model_id, "error": str(error), "pale": [], "faces": [],
                    "quirks": _quirks(name)}
        if report.get("faces"):
            report["name"] = name
            report["quirks"] = _quirks(name)
            return report
    return {"name": name, "model": models[0] if models else None, "faces": [], "pale": [],
            "quirks": _quirks(name), "note": "no model with packed textures"}
