"""The studio's HTTP surface: the page, its script, the JSON routes, the PNG views."""
from __future__ import annotations

import io
import json
import math
import re
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import engine.mesh as block_mesh
from engine import project as project_paths
from engine.collision import apply as collision_apply
from engine.collision.parse_model import load_cubes
from engine.studio import artifacts, payload
from engine.collision.apply import load_overrides, resolve
from engine.studio import paths
from engine.studio.java_payload import java_payload
from engine.studio.cache import cached
from engine.studio.jobs import (DEFAULT_MODE, jobs_payload, start_solve, start_solve_block)
from engine.studio.artifacts import artifact_path, load_artifact
from engine.studio.cells import anchor_triple, cell_offset_of
from engine.studio.payload import (atlas_png_for, block_payload, blocks_payload, index_blocks,
                                   mesh_payload, reset_cell, save_cell, thumb_png, uv_payload)
from engine.studio.pieces import apply_state, resolve_state, shipped_cells
from engine.studio.views import (VIEWS, VIEW_ORDER, VIEW_PX, _CUBES, cubes_for, global_boxes,
                                 parsed_cell, view_bounds, view_png, views_payload)

# The pages and their scripts live with the server that serves them, not in deploy/: deploy holds
# entry scripts, and these are assets.
STATIC = Path(__file__).resolve().parent / "static"
_STUDIO_JS = STATIC / "studio.js"


def studio_script(skip: set[str]) -> bytes:
    """The page's script as served, with the named parts switched off for bisecting."""
    text = _STUDIO_JS.read_text(encoding="utf-8")
    if "gl" in skip:
        text = re.sub(r'gl = \$\(\"gl\"\)\.getContext\([^;]*;',
                      "gl = null;   /* bisect: WebGL 关掉 */", text)
    if "select" in skip:
        text = text.replace("if (first) await select(first.name);", "/* bisect: 不选默认方块 */")
    if "mesh" in skip:
        text = text.replace("    buildGeometry();", "    /* bisect: 不上传几何 */")
    return text.encode("utf-8")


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
            elif parsed.path == "/studio.js":
                skip = {part for part in (qs.get("bisect") or [""])[0].split(",") if part}
                self._send(200, studio_script(skip), "text/javascript; charset=utf-8")
            elif parsed.path.startswith("/v/"):
                # 排查用：同一份页面，按名字关掉一段。用于把"整页黑"缩到某一步。
                skip = sorted(part for part in parsed.path[3:].split(",") if part)
                html = (STATIC / "collision_tuner.html").read_text(encoding="utf-8")
                html = html.replace('/studio.js"', '/studio.js?bisect=' + "%2C".join(skip) + '"')
                self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            elif parsed.path in ("/", "/index.html", "/raw"):
                html = (STATIC / "collision_tuner.html").read_text(encoding="utf-8")
                if parsed.path == "/raw":
                    # 排查用：同一份文档去掉脚本。能画出来就是脚本/画布的问题，画不出来就是样式或结构。
                    html = html.replace('<script src="/studio.js"></script>', "")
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
                item = (qs.get("id") or qs.get("item") or [""])[0]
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
