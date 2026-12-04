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
from engine.studio import artifacts, paths
from engine.studio.cache import cached, invalidate_cache
from engine.studio.payload import (atlas_png_for, block_payload, blocks_payload, index_blocks, mesh_payload, reset_cell, save_cell, thumb_png)
from engine.studio.views import (VIEWS, VIEW_ORDER, VIEW_PX, _CUBES, cubes_for, global_boxes,
                                  parsed_cell, view_bounds, view_png, views_payload)
from engine.studio.artifacts import artifact_names, artifact_path, load_artifact, artifact_path, load_artifact
from engine.studio.pieces import (state_entry, apply_state, _labelled_variants, default_state, resolve_state, _quirks, variant_label, label_groups, _lanes_label, _shape_table_variants, shape_variants_for, block_spec, blockstate_stamp, _non_numeric_props, shipped_cells, piece_cells, piece_overlay, piece_game_cells, unsynced_cells, _placement_item, _row_for)
from engine.studio.cells import (without_cell_props, drawn_cells, cell_offsets, declared_anchor, _anchor_candidate, anchor_triple, cell_offset_of, _cell_key, facing_cell, _variant_rotation, bbox_for, model_bbox, property_ranges, grid_offset, model_span, _cells_from_shape_table, _state_string, STACK_LEVELS, CELL_AXES, FACING_OFFSETS, CELL_AXIS, CELL_PROP_NAMES)

import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))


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

SOURCES = paths.SOURCES
OVERRIDES = paths.OVERRIDES

sys.path.insert(0, str(TOOLS))

sys.path.insert(0, str(TOOLS / "collision"))
sys.path.insert(0, str(DEPLOY))

from PIL import Image, ImageDraw  # noqa: E402

import base64  # noqa: E402

from engine import project as project_paths  # noqa: E402
from apply_collision import boxes_are_sane, load_overrides, resolve  # noqa: E402
import re  # noqa: E402

from apply_collision import diff_game, game_cells  # noqa: E402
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

_CUBES: dict[str, tuple[float, list]] = {}






















def java_payload(name: str) -> dict:
    """Where this block's collision shape lives in Java: file, line, and the constant names.

    "The tuning is not in the block class" is only useful if the reader can get there; this finds
    the declarations the shape comes from (a constants block, a SHAPES array, a shapeFor switch).
    Read-only: it reports lines, it never edits them.
    """
    entry = index_blocks().get(name) or {}
    shape = shipped_shapes().get(name) or {}
    klass = shape.get("class") or entry.get("class")
    result = {"name": name, "class": klass, "file": None, "lines": []}
    if not klass:
        return result
    source_root = project_paths.ROOT / "src/main/java"
    path = None
    for candidate in source_root.rglob(f"{klass}.java"):
        path = candidate
        break
    if path is None:
        return result
    result["file"] = str(path.relative_to(project_paths.ROOT)).replace("\\", "/")
    patterns = (
        ("constant", re.compile(r"\b(?:private|public|protected)?\s*static\s+final\s+VoxelShape\s+(\w+)")),
        ("array", re.compile(r"\bVoxelShape\[\]\s+(\w+)")),
        ("switch", re.compile(r"shapeFor\s*\(|switch\s*\(\s*state\.getValue")),
    )
    # 形状常常不住在方块类里：*CollisionShapes.java 才是常量表（公告栏、挂件、细高件都是这样）。
    base = klass[:-len("Block")] if klass.endswith("Block") else klass
    sources = [path] + sorted(p for p in source_root.rglob(f"{base}*Shapes.java"))
    seen = set()
    for source in sources:
        for number, text in enumerate(source.read_text(encoding="utf-8").splitlines(), start=1):
            for kind, pattern in patterns:
                match = pattern.search(text)
                if not match:
                    continue
                label = match.group(1) if match.groups() else "shapeFor"
                key = (source.name, number)
                if key in seen:
                    break
                seen.add(key)
                result["lines"].append({
                    "file": str(source.relative_to(project_paths.ROOT)).replace("\\", "/"),
                    "line": number, "kind": kind, "name": label, "text": text.strip()[:120]})
                break
    return result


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















# Properties that split one piece across two block positions, and where each value sits.
# vanilla calls them half/part; a mod may add its own, and the rule is only used when the property
# exists and both values are known.




















# 多格方块的格偏移跟着朝向转，规则由方块自己定（ArchBlock.rotateOffset：dx=槽位，dz=深度）。
# 键仍是 "层,列,行"（level→y、column→x、row→z），但列/行由旋转后的世界偏移反推，
# 这样页面按 cellOrigin 抬盒子时，抬的就是游戏里那一格的位置。





































_THUMBS: dict[str, bytes | None] = {}
_MESHES: dict[tuple[str, float], dict] = {}












































JOBS: dict[str, dict] = {}
JOBS_LOCK = threading.Lock()


def _drain(job: dict, proc: subprocess.Popen) -> None:
    assert proc.stdout is not None
    for line in proc.stdout:
        with JOBS_LOCK:
            job["log"] = (job["log"] + line)[-8000:]
    code = proc.wait()
    with JOBS_LOCK:
        job["done"] = True
        job["code"] = code
        job["status"] = "done" if code == 0 and artifact_path(job["name"]).is_file() else "failed"


SOLVE_MODES = {
    # 实测（41 element 的挂架件）：fast 3.8 s / 39 盒，exact 162.3 s / 89 盒。
    # 慢的那个买的是"空气暴露 0%"，不是"能跑"；默认给人快的那条，慢的显式选。
    "fast": ("贴合轮廓（秒级，允许斜体下方透气）", ["--allow-exposure"]),
    "exact": ("零空气暴露（分钟级，盒子更多）", []),
}
DEFAULT_MODE = "fast"


def solve_command(model: Path, out: Path, res: int, mode: str) -> list[str]:
    if mode not in SOLVE_MODES:
        raise ValueError(f"mode must be one of {sorted(SOLVE_MODES)}, got {mode!r}")
    return [sys.executable, "run.py", str(model), "--res", str(res), "--json", str(out),
            "--no-validate", *SOLVE_MODES[mode][1]]


def start_solve(source: str, name: str, res: int, mode: str = DEFAULT_MODE) -> dict:
    model = (paths.SOURCES / source).resolve()
    if not model.is_file():
        return {"error": f"no model at {model}"}
    return _launch(model, name, res, mode)


def start_solve_block(block_id: str, res: int, mode: str = DEFAULT_MODE) -> dict:
    """Solve from the block's own model, so an untouched block can be tuned without a .bbmodel path."""
    entry = index_blocks().get(block_id)
    if not entry:
        return {"error": f"{block_id}: not in the block index (run index-blocks)"}
    picked = solvable_model(entry)
    if not picked:
        return {"error": f"{block_id}: no model with its own elements"}
    model_id, path = picked
    result = _launch(path, block_id, res, mode)
    result["model"] = model_id
    return result


def _launch(model: Path, name: str, res: int, mode: str) -> dict:
    if mode not in SOLVE_MODES:
        return {"error": f"mode must be one of {sorted(SOLVE_MODES)}"}
    out = artifact_path(name)
    with JOBS_LOCK:
        for job in JOBS.values():
            if not job["done"] and job["name"] == name:
                return {"error": f"{name}: already solving", "job": job["id"]}
        job = {"id": uuid.uuid4().hex[:8], "name": name, "source": str(model), "res": res, "mode": mode,
               "started": time.time(), "done": False, "code": None, "status": "running", "log": ""}
        JOBS[job["id"]] = job
    cmd = solve_command(model, out, res, mode)
    proc = subprocess.Popen(cmd, cwd=str(TOOLS / "collision"), stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    job["pid"] = proc.pid
    threading.Thread(target=_drain, args=(job, proc), daemon=True).start()
    return {"job": job["id"], "name": name, "out": str(out)}


def jobs_payload() -> dict:
    with JOBS_LOCK:
        rows = []
        for job in JOBS.values():
            rows.append({key: job[key] for key in ("id", "name", "status", "code", "started", "done", "mode")}
                        | {"elapsed": round(time.time() - job["started"], 1),
                           "tail": job["log"][-1200:]})
        return {"jobs": sorted(rows, key=lambda row: row["started"], reverse=True)}

_CACHE_LOCK = threading.Lock()
_CACHE_GEN = [0]           # 任何写操作 +1；缓存按代失效
_PAYLOAD_CACHE: dict[tuple, tuple] = {}






class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def _send(self, status: int, body: bytes, content_type: str):
        # 浏览器弃掉旧请求时写回必然 WinError 10054；那是没人收结果，不是错误。
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            self.close_connection = True

    def _json(self, data, status: int = 200):
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length).decode("utf-8")) if length else {}

    def do_GET(self):
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        # 页面打不开时，第一条要分清的事是"请求有没有到服务端"。把每一行都写进日志，
        # 这样"黑屏"可以靠一次刷新在日志里出现/不出现来定性，而不是靠猜浏览器。
        if parsed.path not in ("/api/atlas", "/api/thumb"):
            ua = (self.headers.get("User-Agent") or "")[:120]
            # 标出"真人浏览器"和"无头测试"：排查时最需要区分这两种请求。
            kind = "HEADLESS" if "Headless" in ua else ("EDGE" if "Edg/" in ua else "OTHER")
            print(f"{time.strftime('%H:%M:%S')} {kind} GET {self.path} ua={ua}", file=sys.stderr, flush=True)
        try:
            if parsed.path == "/plain":
                # 排查用：最小页面。它能看到而主页看不到，就说明浏览器没问题，是主页这边的事。
                self._send(200, (
                    "<!doctype html><meta charset='utf-8'><title>plain</title>"
                    "<body style='margin:0;background:#123;color:#fff;font:24px monospace'>"
                    "<div style='padding:24px;background:#c33'>PLAIN OK · 这个红块说明 HTML 渲染正常"
                    "<div id='t' style='margin-top:10px;font-size:16px'>脚本…</div></div>"
                    "<script>document.getElementById('t').textContent='脚本也跑了 · '+innerWidth+'x'+innerHeight+' dpr '+devicePixelRatio;</script>"
                ).encode("utf-8"), "text/html; charset=utf-8")
            elif parsed.path.startswith("/v/"):
                # 排查用：同一份文档，按名字关掉一段。用于把"整页黑"缩到某一步。
                skip = {part for part in parsed.path[3:].split(",") if part}
                html = (DEPLOY / "collision_tuner.html").read_text(encoding="utf-8")
                if "gl" in skip:
                    html = re.sub(r"gl = \$\(\"gl\"\)\.getContext\([^;]*;",
                                  "gl = null;   /* bisect: WebGL 关掉 */", html)
                if "select" in skip:
                    html = html.replace("if (first) await select(first.name);", "/* bisect: 不选默认方块 */")
                if "mesh" in skip:
                    html = html.replace("    buildGeometry();", "    /* bisect: 不上传几何 */")
                self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            elif parsed.path in ("/", "/index.html", "/raw"):
                html = (DEPLOY / "collision_tuner.html").read_text(encoding="utf-8")
                if parsed.path == "/raw":
                    # 排查用：同一份文档去掉脚本。能画出来就是脚本/画布的问题，画不出来就是样式或结构。
                    html = re.sub(r"<script[\s\S]*?</script>", "", html)
                self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            elif parsed.path == "/api/blocks":
                self._json(blocks_payload())
            elif parsed.path == "/api/block":
                name = (qs.get("name") or [""])[0]
                state = (qs.get("state") or [None])[0]
                self._json(cached(("block", name, state),
                                  lambda: block_payload(name, state)))
            elif parsed.path == "/api/view":
                name = (qs.get("name") or [""])[0]
                key = (qs.get("view") or ["front"])[0]
                if key not in VIEWS:
                    self._json({"error": f"view must be one of {VIEW_ORDER}"}, 400)
                    return
                px = int((qs.get("px") or [str(VIEW_PX)])[0])
                artifact = load_artifact(name)
                cells, _problems = resolve(artifact, name, load_overrides(paths.OVERRIDES))
                self._send(200, view_png(artifact, cells, key, px), "image/png")
            elif parsed.path == "/api/java":
                self._json(java_payload((qs.get("name") or [""])[0]))
            elif parsed.path == "/api/uv":
                try:
                    threshold = float((qs.get("threshold") or ["0.2"])[0])
                except ValueError:
                    threshold = 0.2
                name = (qs.get("name") or [""])[0]
                self._json(cached(("uv", name, threshold),
                                  lambda: uv_payload(name, threshold)))
            elif parsed.path == "/api/jobs":
                self._json(jobs_payload())
            elif parsed.path == "/api/thumb":
                item = (qs.get("id") or [""])[0]
                data = thumb_png(item)
                if data is None:
                    self._send(404, b"", "image/png")
                else:
                    self._send(200, data, "image/png")
            elif parsed.path == "/api/mesh":
                name = (qs.get("name") or [""])[0]
                state = (qs.get("state") or [""])[0] or None
                assemble = (qs.get("assemble") or [""])[0] in ("1", "true")
                options = {key[4:]: values[0] for key, values in qs.items() if key.startswith("opt.")}
                payload = cached(("mesh", name, state, assemble, tuple(sorted(options.items()))),
                                 lambda: mesh_payload(name, state, assemble, options))
                if payload.get("error"):
                    self._json(payload, 404)
                else:
                    self._json(payload)
            elif parsed.path == "/api/atlas":
                name = (qs.get("name") or [""])[0]
                data = atlas_png_for(name, (qs.get("state") or [""])[0] or None)
                if data is None:
                    self._send(404, b"", "image/png")
                else:
                    self._send(200, data, "image/png")
            else:
                self._json({"error": "not found"}, 404)
        except FileNotFoundError as error:
            self._json({"error": str(error)}, 404)
        except Exception as error:
            self._json({"error": f"{type(error).__name__}: {error}"}, 500)

    def do_POST(self):
        parsed = urlparse(self.path)
        try:
            payload = self._body()
            if parsed.path == "/api/solve":
                if payload.get("block"):
                    result = start_solve_block(payload["block"], int(payload.get("res") or 16),
                                               payload.get("mode") or DEFAULT_MODE)
                else:
                    result = start_solve(payload["source"], payload.get("name") or Path(payload["source"]).stem,
                                         int(payload.get("res") or 16), payload.get("mode") or DEFAULT_MODE)
            elif parsed.path == "/api/cell":
                result = save_cell(payload["block"], payload["cell"], payload["boxes"],
                                   payload.get("note"), payload.get("state"))
            elif parsed.path == "/api/reset":
                result = reset_cell(payload["block"], payload.get("cell"), payload.get("state"))
            else:
                self._json({"error": "not found"}, 404)
                return
            self._json(result, 400 if result.get("error") else 200)
        except KeyError as error:
            self._json({"error": f"missing field {error}"}, 400)
        except Exception as error:
            self._json({"error": f"{type(error).__name__}: {error}"}, 500)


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








