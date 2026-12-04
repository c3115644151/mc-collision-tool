"""The icon tuner's HTTP surface: page, script, items, thumbnails, save/reset."""
from __future__ import annotations

import base64
import io
import json
import re
import sys
from http.server import BaseHTTPRequestHandler
from typing import Any
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from PIL import Image

_DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
from engine.icons import panel as panel_sprites
from engine.icons import studio as icon_studio
from engine.icons.icon_overrides import load_overrides, save_overrides
from engine.icons.ids import tab_sections
from engine.icons.normalizer import load_model_with_parent
from engine.icons.studio import ASSETS, ICON_SIZE, MOD_ID, ROOT
from engine.icons.thumb import render_thumb

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def _send(self, status: int, body: bytes, content_type: str):
        # 浏览器会在用户连点图标时弃掉旧请求，服务端此时写回 socket 必然 WinError 10054。
        # 这不是错误，只是没人收结果；静默掉，别让它污染日志、更别打断后续请求。
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            # Never cache: this dev tool is edited live and a stale page shows old
            # layout/CSS, which is exactly the kind of false verification to avoid.
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            self.close_connection = True

    def _json(self, data: Any, status: int = 200):
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        path = parsed.path
        try:
            if path == "/" or path == "/index.html":
                html = (_DEPLOY / "icon_tuner.html").read_text(encoding="utf-8")
                self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            elif path == "/icon_tuner.js":
                script = (_DEPLOY / "icon_tuner.js").read_text(encoding="utf-8")
                self._send(200, script.encode("utf-8"), "text/javascript; charset=utf-8")
            elif path == "/api/items":
                overrides = load_overrides()
                ids = icon_studio.item_ids()
                sections = tab_sections(ROOT)
                group_of = {item_id: title for title, members in sections for item_id in members}
                ordered = [{"id": item_id, "group": group_of.get(item_id, ""),
                            "overridden": item_id in overrides} for item_id in ids]
                counts: dict[str, int] = {}
                for entry in ordered:
                    if entry["group"]:
                        counts[entry["group"]] = counts.get(entry["group"], 0) + 1
                self._json({"items": ordered, "count": len(ids),
                            "sections": [{"title": title, "count": counts.get(title, 0)}
                                         for title, _members in sections if counts.get(title)]})
            elif path == "/api/source-options":
                # candidate GUI source models: every block model with elements
                options = []
                for model_path in sorted((ASSETS / "models/block").glob("*.json")):
                    m = load_model_with_parent(model_path, ASSETS / "models", MOD_ID)
                    if m and m.get("elements"):
                        options.append(f"{MOD_ID}:block/{model_path.stem}")
                self._json({"options": options})
            elif path == "/api/overrides":
                self._json({"version": 1, "items": load_overrides()})
            elif path == "/api/panel":
                rows = int((qs.get("rows") or ["1"])[0])
                cols = int((qs.get("cols") or ["6"])[0])
                self._send(200, panel_sprites.vanilla_panel_png(rows, cols), "image/png")
            elif path == "/api/slot":
                # The grid cell background: vanilla's own 18x18 slot sprite.
                self._send(200, panel_sprites.vanilla_slot_png(), "image/png")
            elif path == "/api/thumb":
                item_id = qs.get("item", [""])[0]
                px = int(qs.get("px", [str(ICON_SIZE)])[0] or ICON_SIZE)
                data = render_thumb(item_id, size=px) if item_id else None
                if data is None:
                    self._send(404, b"not found", "text/plain")
                else:
                    # <img src> needs raw PNG bytes, not a JSON wrapper.
                    self._send(200, base64.b64decode(data), "image/png")
            elif path == "/api/preview":
                item_id = qs.get("item", [""])[0]
                if not item_id:
                    self._json({"error": "missing item"}, 400); return
                # 没有 candidate 参数 = "按游戏内的值"；空 candidate = "按未调默认值"。
                # 两者不能混，否则前端没法表达"预览自动状态"。
                candidate = json.loads(qs["candidate"][0]) if "candidate" in qs else None
                image, report = icon_studio.render_preview(item_id, candidate)
                buf = io.BytesIO(); image.save(buf, format="PNG")
                self._json({"png": base64.b64encode(buf.getvalue()).decode("ascii"), "report": report})
            else:
                self._json({"error": "not found"}, 404)
        except Exception as error:
            self._json({"error": str(error)}, 500)

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/api/overrides":
            self._json({"error": "not found"}, 404); return
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        previous = load_overrides()
        # 默认按"逐项增量"写：前端只提交自己动过的那几项（set），重置走 remove。
        # 整份覆盖（items）仍然支持，但只给快照还原这类工具用——页面里那份内存副本
        # 可能是几小时前加载的，整份回写会把这期间别人存的调参抹掉。
        merged, mode, error = icon_studio.apply_override_payload(previous, payload)
        if error:
            self._json({"error": error}, 400); return
        path = save_overrides(merged)
        stale, removed = icon_studio.geometry_changes(merged, previous)
        regenerated = [i for i in stale + removed if icon_studio.regenerate_item(i)]
        self._json({"saved": str(path), "mode": mode, "count": len(load_overrides()),
                    "regenerated": regenerated,
                    "reverted": [i for i in removed if i in regenerated]})
