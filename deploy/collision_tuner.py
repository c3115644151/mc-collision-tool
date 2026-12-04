#!/usr/bin/env python3
"""Collision tuner: edit the solver's boxes by hand, see the shape, save the override.

The solver takes minutes per model and its answer is a starting point, not the truth: a slat
that should not block, a box that is 2px too tall. Re-solving after every edit is therefore not
an option, and editing the Java loses the next regeneration. This tool is the missing middle:
it reads the artifact run.py --json wrote, shows the model and the boxes as three overlaid
projections, lets you change the six numbers of one box, and writes the change to
artwork/overrides/collision_overrides.json -- the same file apply_collision.py and the
gate-collision-overrides test read.

Endpoints
    GET  /                     the page
    GET  /api/blocks           artifacts on disk, with override state
    GET  /api/block?name=ID    resolved cells, three planes, Java per cell
    GET  /api/jobs             solve jobs (the solver runs in the background)
    POST /api/solve            {source, name, res} start a solve that writes an artifact
    POST /api/cell             {block, cell, boxes} replace one cell in the override file
    POST /api/reset            {block, cell?} drop a cell (or the whole block) from the override

Nothing here writes Java: the Java pane is an output of the resolved cells, and pasting it is
the step where a person decides the block class has changed.
"""
from __future__ import annotations
import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))

from engine.studio import artifacts, paths
from engine.studio.server import Handler
from engine.studio.jobs import jobs_payload, start_solve, start_solve_block
from engine.studio.payload import uv_payload
from engine.studio.cache import cached, invalidate_cache
from engine.studio.java_payload import java_payload
from engine.studio.payload import (atlas_png_for, block_payload, blocks_payload, index_blocks, mesh_payload, reset_cell, save_cell, thumb_png)
from engine.studio.views import (VIEWS, VIEW_ORDER, VIEW_PX, cubes_for, global_boxes,
                                  parsed_cell, view_bounds, view_png, views_payload)
from engine.studio.artifacts import artifact_names, artifact_path, load_artifact
from engine.studio.pieces import (state_entry, apply_state, _labelled_variants, default_state, resolve_state, _quirks, variant_label, label_groups, _lanes_label, _shape_table_variants, shape_variants_for, block_spec, blockstate_stamp, _non_numeric_props, shipped_cells, piece_cells, piece_overlay, piece_game_cells, unsynced_cells, _placement_item, _row_for)
from engine.studio.cells import (without_cell_props, drawn_cells, cell_offsets, declared_anchor, _anchor_candidate, anchor_triple, cell_offset_of, _cell_key, facing_cell, _variant_rotation, bbox_for, model_bbox, property_ranges, grid_offset, model_span, _cells_from_shape_table, _state_string, STACK_LEVELS, CELL_AXES, FACING_OFFSETS, CELL_AXIS, CELL_PROP_NAMES)

import argparse
import io
import functools
import json
import math
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parent
DEPLOY = Path(__file__).resolve().parent




sys.path.insert(0, str(DEPLOY))
from engine.project import collision_overrides, model_sources  # noqa: E402


sys.path.insert(0, str(TOOLS))

sys.path.insert(0, str(TOOLS / "collision"))
sys.path.insert(0, str(DEPLOY))

from PIL import Image, ImageDraw  # noqa: E402

import base64  # noqa: E402

from engine import project as project_paths  # noqa: E402
from engine.collision.apply import boxes_are_sane, load_overrides, resolve  # noqa: E402
import re  # noqa: E402

from engine.collision.apply import diff_game, game_cells  # noqa: E402
from engine import mesh as block_mesh
from engine import geometry_plugin  # noqa: E402
import uv_probe  # noqa: E402
from engine.studio.index import shipped_shapes  # noqa: E402
from engine.studio.index import normalise_state  # noqa: E402
from engine.mesh import (atlas_png, atlas_png_for_block, build_block_mesh, build_mesh,  # noqa: E402
                        variant_props, variant_states)
from engine.collision.generate import to_java  # noqa: E402
from engine import variant_labels  # noqa: E402
from engine.collision.parse_model import cube_aabb, load_cubes  # noqa: E402

# 三个正交视图，按观察者在哪一侧定义屏幕轴，而不是按"哪个轴看起来顺眼"：
#   front 站在 +z 看 -z：x 向右、y 向上、z 越大越近
#   side  站在 +x 看 -x：z 向左（所以要反向）、y 向上、x 越大越近
#   top   站在 +y 看 -y：x 向右、z 向上（反向）、y 越大越近








































# Properties that split one piece across two block positions, and where each value sits.
# vanilla calls them half/part; a mod may add its own, and the rule is only used when the property
# exists and both values are known.




















# 多格方块的格偏移跟着朝向转，规则由方块自己定（ArchBlock.rotateOffset：dx=槽位，dz=深度）。
# 键仍是 "层,列,行"（level→y、column→x、row→z），但列/行由旋转后的世界偏移反推，
# 这样页面按 cellOrigin 抬盒子时，抬的就是游戏里那一格的位置。








































































































def prewarm() -> None:
    """后台把列表与每个状态的盒子/网格算进缓存：点第一个方块时不该再等 8 秒。"""
    try:
        listing = blocks_payload()
    except Exception as error:  # noqa: BLE001 - 预热失败只能拖慢，不该让服务起不来
        print(f"prewarm list failed: {error}", file=sys.stderr)
        return
    names = [row["name"] for row in listing.get("blocks") or [] if row.get("kind") == "block"]
    queue = []
    for name in names:
        row = next(r for r in listing["blocks"] if r["name"] == name)
        # 首屏默认态（state=None）与列表里的每个状态都要预热：key 里 None 是一个独立条目。
        queue.append((name, None))
        for state in (row.get("states") or []):
            queue.append((name, state))
    from concurrent.futures import ThreadPoolExecutor
    def warm_once(pair):
        name, state = pair
        try:
            cached(("block", name, state), lambda: block_payload(name, state))
            cached(("mesh", name, state, False), lambda: mesh_payload(name, state, False))
        except Exception:  # noqa: BLE001 - 单块失败不影响其余
            pass
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(warm_once, queue))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    print(f"Collision tuner: {len(artifact_names())} artifact(s) in {artifacts.ARTIFACTS}")
    print(f"Overrides: {paths.OVERRIDES}")
    print(f"http://{args.host}:{args.port}")
    try:
        server = ThreadingHTTPServer((args.host, args.port), Handler)
    except OSError as error:
        # 端口被占多半是上一次的实例还活着（关掉启动它的 shell 不会杀掉 python 子进程），
        # 这时静默退出比让人对着一个连不上的地址排查要好。
        print(f"cannot listen on {args.host}:{args.port}: {error}", file=sys.stderr)
        return 1
    # 列表是首屏的第一请求，先同步算好（约 9 s 启动成本），再让预热去填每个状态的盒子。
    started = time.time()
    blocks_payload()
    print(f"list ready in {time.time() - started:.1f}s")
    threading.Thread(target=prewarm, name="prewarm", daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())








