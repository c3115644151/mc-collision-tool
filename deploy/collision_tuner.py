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

import argparse
import io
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
ARTIFACTS = ROOT / "build" / "collision"

sys.path.insert(0, str(DEPLOY))
from project_paths import collision_overrides, model_sources  # noqa: E402

SOURCES = model_sources()
OVERRIDES = collision_overrides()

sys.path.insert(0, str(TOOLS / "collision"))
sys.path.insert(0, str(DEPLOY))

from PIL import Image, ImageDraw  # noqa: E402

from apply_collision import boxes_are_sane, load_overrides, resolve  # noqa: E402
from generate import to_java  # noqa: E402
from parse_model import cube_aabb, load_cubes  # noqa: E402

# 三个正交视图，按观察者在哪一侧定义屏幕轴，而不是按"哪个轴看起来顺眼"：
#   front 站在 +z 看 -z：x 向右、y 向上、z 越大越近
#   side  站在 +x 看 -x：z 向左（所以要反向）、y 向上、x 越大越近
#   top   站在 +y 看 -y：x 向右、z 向上（反向）、y 越大越近
VIEWS = {
    "front": ("前视图（从南看）", 0, False, 1, False, 2),
    "side": ("侧视图（从东看）", 2, True, 1, False, 0),
    "top": ("俯视图（从上看）", 0, False, 2, True, 1),
}
VIEW_ORDER = ("front", "side", "top")
VIEW_PX = 512  # 面板宽约 400 px：画小了会被浏览器放大成马赛克
GRID_STEP = 16.0

_CUBES: dict[str, tuple[float, list]] = {}


def artifact_path(name: str) -> Path:
    return ARTIFACTS / f"{name}.json"


def artifact_names() -> list[str]:
    if not ARTIFACTS.is_dir():
        return []
    return sorted(path.stem for path in ARTIFACTS.glob("*.json"))


def load_artifact(name: str) -> dict:
    path = artifact_path(name)
    if not path.is_file():
        raise FileNotFoundError(f"{name}: no artifact at {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def parsed_cell(cell: str) -> tuple[int, int, int]:
    parts = [int(v) for v in cell.split(",")]
    if len(parts) != 3:
        raise ValueError(f"cell {cell!r}: expected gx,gy,gz")
    return parts[0], parts[1], parts[2]


def cubes_for(model: str) -> list:
    key = str(model)
    stamp = Path(key).stat().st_mtime if Path(key).is_file() else 0.0
    cached = _CUBES.get(key)
    if cached and cached[0] == stamp:
        return cached[1]
    cubes = load_cubes(key)
    _CUBES[key] = (stamp, cubes)
    return cubes


def global_boxes(cells: dict) -> list[list[float]]:
    """Cell-local boxes lifted into model space, so one projection covers a multi-cell model."""
    out = []
    for cell, boxes in cells.items():
        gx, gy, gz = parsed_cell(cell)
        offset = (16.0 * gx, 16.0 * gy, 16.0 * gz)
        for box in boxes:
            out.append([box[0] + offset[0], box[1] + offset[1], box[2] + offset[2],
                        box[3] + offset[0], box[4] + offset[1], box[5] + offset[2]])
    return out


def view_bounds(cubes: list, boxes: list) -> tuple[float, float, float, float, float, float]:
    xs, ys, zs = [], [], []
    for aabb in [cube_aabb(cube) for cube in cubes] + list(boxes):
        xs += [aabb[0], aabb[3]]
        ys += [aabb[1], aabb[4]]
        zs += [aabb[2], aabb[5]]
    if not xs:
        return (0.0, 16.0, 0.0, 16.0, 0.0, 16.0)
    return (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))


def view_png(artifact: dict, cells: dict, key: str, px: int = VIEW_PX) -> bytes:
    """One orthographic view of the model with the collision boxes drawn over it.

    ASCII was unreadable: a wall of '*' says nothing about which part of the furniture a box
    swallows. Here the model is flat-shaded per element (so seams stay visible), the boxes are a
    translucent red fill with a bright outline, and both share one pixel scale so the overlay
    sits where it really sits.
    """
    label, h_axis, h_rev, v_axis, v_rev, d_axis = VIEWS[key]
    cubes = cubes_for(artifact["model"])
    boxes = global_boxes(cells)
    bounds = view_bounds(cubes, boxes)
    lo = [bounds[0] - 0.5, bounds[2] - 0.5, bounds[4] - 0.5]
    hi = [bounds[1] + 0.5, bounds[3] + 0.5, bounds[5] + 0.5]
    h_span = hi[h_axis] - lo[h_axis]
    v_span = hi[v_axis] - lo[v_axis]
    scale = px / max(h_span, v_span, 1e-6)
    width = max(1, int(round(h_span * scale)))
    height = max(1, int(round(v_span * scale)))
    image = Image.new("RGB", (width, height), (18, 18, 18))
    draw = ImageDraw.Draw(image, "RGBA")

    def rect(aabb) -> list[float]:
        h0, h1 = aabb[h_axis], aabb[h_axis + 3]
        v0, v1 = aabb[v_axis], aabb[v_axis + 3]
        x0 = (hi[h_axis] - h1) * scale if h_rev else (h0 - lo[h_axis]) * scale
        x1 = (hi[h_axis] - h0) * scale if h_rev else (h1 - lo[h_axis]) * scale
        y0 = (hi[v_axis] - v1) * scale if v_rev else (v0 - lo[v_axis]) * scale
        y1 = (hi[v_axis] - v0) * scale if v_rev else (v1 - lo[v_axis]) * scale
        # 屏幕 y 向下、模型 v 向上，所以翻转一次。
        return [x0, height - y1, x1, height - y0]

    def ticks(axis: int):
        value = math.ceil(lo[axis] / GRID_STEP) * GRID_STEP
        while value < hi[axis] - 1e-9:
            yield value
            value += GRID_STEP

    # 一格一根线：没有它，"这个盒子高了两像素"在画面上没有刻度可对着读。
    for value in ticks(h_axis):
        x = rect([value, 0, 0, value, 0, 0])[0]
        draw.line([(x, 0), (x, height)], fill=(38, 38, 38))
    for value in ticks(v_axis):
        y = rect([0, value, 0, 0, value, 0])[1]
        draw.line([(0, y), (width, y)], fill=(38, 38, 38))

    # 深度从远到近画：近的元素覆盖远的，和眼睛看到的一致。
    for index, cube in enumerate(sorted(cubes, key=lambda c: cube_aabb(c)[d_axis])):
        shade = 72 + (index * 37) % 38
        draw.rectangle(rect(cube_aabb(cube)), fill=(shade, shade + 4, shade + 9),
                       outline=(112, 118, 126))

    for box in boxes:
        # 填充很淡（模型还要透出来），描边给到 2 px：320 px 的视图上，1 px 的边会被缩掉。
        draw.rectangle(rect(box), fill=(255, 64, 64, 34), outline=(255, 96, 96, 255), width=2)

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def views_payload(name: str, artifact: dict, cells: dict) -> list[dict]:
    """URLs, not pixels: the browser caches <img> per URL, and a stale view is a false reading."""
    token = f"{int(artifact_path(name).stat().st_mtime)}-{int(OVERRIDES.stat().st_mtime) if OVERRIDES.is_file() else 0}"
    return [{"key": key, "label": VIEWS[key][0],
             "url": f"/api/view?name={quote(name)}&view={key}&v={token}"} for key in VIEW_ORDER]


def block_payload(name: str) -> dict:
    artifact = load_artifact(name)
    cells, problems = resolve(artifact, name, load_overrides(OVERRIDES))
    entry = load_overrides(OVERRIDES).get(name) or {}
    return {
        "name": name,
        "model": artifact["model"],
        "res": artifact.get("res"),
        "cells": cells,
        "default": {key: [list(b) for b in boxes] for key, boxes in artifact.get("cells", {}).items()},
        "overridden": sorted((entry.get("cells") or {}).keys()),
        "note": entry.get("note", ""),
        "java": {cell: to_java(boxes) for cell, boxes in cells.items()},
        "views": views_payload(name, artifact, cells),
        "problems": problems,
    }


def blocks_payload() -> dict:
    overrides = load_overrides(OVERRIDES)
    rows = []
    for name in artifact_names():
        try:
            artifact = load_artifact(name)
            cells = artifact.get("cells", {})
            rows.append({"name": name, "cells": len(cells),
                         "boxes": sum(len(v) for v in cells.values()),
                         "model": Path(artifact["model"]).name,
                         "overridden": len((overrides.get(name) or {}).get("cells") or {})})
        except Exception as error:  # a half-written artifact must not take the list down
            rows.append({"name": name, "error": str(error)})
    return {"blocks": rows, "sources": [str(p.relative_to(SOURCES)) for p in sorted(SOURCES.rglob("*.bbmodel"))]}


def write_overrides(overrides: dict) -> Path:
    OVERRIDES.parent.mkdir(parents=True, exist_ok=True)
    OVERRIDES.write_text(json.dumps(overrides, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                         encoding="utf-8", newline="\n")
    return OVERRIDES


def save_cell(block: str, cell: str, boxes: list, note: str | None = None) -> dict:
    artifact = load_artifact(block)
    known = artifact.get("cells", {})
    if cell not in known:
        return {"error": f"cell {cell!r} is not in {block}: {sorted(known)}"}
    problems = boxes_are_sane(boxes)
    if problems:
        return {"error": "; ".join(problems)}
    overrides = load_overrides(OVERRIDES)
    entry = overrides.setdefault(block, {"cells": {}})
    entry.setdefault("cells", {})[cell] = [list(box) for box in boxes]
    if note is not None:
        entry["note"] = note
    overrides[block] = entry
    write_overrides(overrides)
    return {"saved": str(OVERRIDES), "block": block, "cell": cell}


def reset_cell(block: str, cell: str | None) -> dict:
    overrides = load_overrides(OVERRIDES)
    if block not in overrides:
        return {"removed": False}
    if cell:
        (overrides[block].get("cells") or {}).pop(cell, None)
        if not overrides[block].get("cells"):
            overrides.pop(block)
    else:
        overrides.pop(block)
    write_overrides(overrides)
    return {"removed": True, "block": block, "cell": cell}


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
    # 实测（coat_rack，41 element）：fast 3.8 s / 39 盒，exact 162.3 s / 89 盒。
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
    model = (SOURCES / source).resolve()
    if not model.is_file():
        return {"error": f"no model at {model}"}
    if mode not in SOLVE_MODES:
        return {"error": f"mode must be one of {sorted(SOLVE_MODES)}"}
    out = artifact_path(name)
    with JOBS_LOCK:
        for job in JOBS.values():
            if not job["done"] and job["name"] == name:
                return {"error": f"{name}: already solving", "job": job["id"]}
        job = {"id": uuid.uuid4().hex[:8], "name": name, "source": source, "res": res, "mode": mode,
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
        try:
            if parsed.path in ("/", "/index.html"):
                html = (DEPLOY / "collision_tuner.html").read_text(encoding="utf-8")
                self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            elif parsed.path == "/api/blocks":
                self._json(blocks_payload())
            elif parsed.path == "/api/block":
                self._json(block_payload((qs.get("name") or [""])[0]))
            elif parsed.path == "/api/view":
                name = (qs.get("name") or [""])[0]
                key = (qs.get("view") or ["front"])[0]
                if key not in VIEWS:
                    self._json({"error": f"view must be one of {VIEW_ORDER}"}, 400)
                    return
                px = int((qs.get("px") or [str(VIEW_PX)])[0])
                artifact = load_artifact(name)
                cells, _problems = resolve(artifact, name, load_overrides(OVERRIDES))
                self._send(200, view_png(artifact, cells, key, px), "image/png")
            elif parsed.path == "/api/jobs":
                self._json(jobs_payload())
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
                result = start_solve(payload["source"], payload.get("name") or Path(payload["source"]).stem,
                                     int(payload.get("res") or 16), payload.get("mode") or DEFAULT_MODE)
            elif parsed.path == "/api/cell":
                result = save_cell(payload["block"], payload["cell"], payload["boxes"], payload.get("note"))
            elif parsed.path == "/api/reset":
                result = reset_cell(payload["block"], payload.get("cell"))
            else:
                self._json({"error": "not found"}, 404)
                return
            self._json(result, 400 if result.get("error") else 200)
        except KeyError as error:
            self._json({"error": f"missing field {error}"}, 400)
        except Exception as error:
            self._json({"error": f"{type(error).__name__}: {error}"}, 500)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    print(f"Collision tuner: {len(artifact_names())} artifact(s) in {ARTIFACTS}")
    print(f"Overrides: {OVERRIDES}")
    print(f"http://{args.host}:{args.port}")
    try:
        server = ThreadingHTTPServer((args.host, args.port), Handler)
    except OSError as error:
        # 端口被占多半是上一次的实例还活着（关掉启动它的 shell 不会杀掉 python 子进程），
        # 这时静默退出比让人对着一个连不上的地址排查要好。
        print(f"cannot listen on {args.host}:{args.port}: {error}", file=sys.stderr)
        return 1
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

