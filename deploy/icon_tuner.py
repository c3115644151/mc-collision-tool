#!/usr/bin/env python3
"""Local GUI-icon tuner: render any item's icon with candidate overrides, exactly
the way the generator would, and serve a tiny HTML editor over http.server.

The engine half (item list, override table, preview, regeneration) lives in
engine/icons/studio.py; the HTTP surface in engine/studio/icon_server.py. This is
the process that starts them.

    .venv\Scripts\python.exe tools/deploy/icon_tuner.py [--port 8765]
"""
from __future__ import annotations

import argparse
import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))


from http.server import ThreadingHTTPServer

from engine.studio.icon_server import Handler
from engine.icons.studio import item_ids


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    ids = item_ids()
    print(f"GUI icon tuner: {len(ids)} items, http://{args.host}:{args.port}")
    print("Offline software preview; use game screenshots for final acceptance.")
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
