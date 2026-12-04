"""Geometry plug-in contract: renderer-drawn blocks live in the project, not in this engine.

Some blocks have no useful blockstate model: the client builds their geometry in code from data
files (a multi-part piece lays lanes out of a parts table). The engine cannot know that recipe -- and
must not: any constant about one mod's block makes every other mod's blocks look broken.

So the project declares a module at art/index/studio_geometry.py (path configurable), exposing:

    describe(block_id: str) -> dict | None
        {"options": [{"key": "neighbors", "label": "...", "values": [{"value": "..",
                       "label": ".."}, ...], "default": ".."}],
         "note": "..."}        # optional; shown next to the viewport
        Options are free-form: the engine renders one <select> per option and passes the chosen
        values back in `options`. Nothing here is engine vocabulary.

    mesh(block_id: str, state: str, options: dict) -> dict | None
        {"elements": [...java_block elements...], "textures": {...},
         "x": deg, "yaw": deg, "lift": [x, y, z]}   # degrees/lift in model pixels
        Elements are ordinary java_block elements (from/to/faces/uv), so the engine's atlas, uv
        and quoting logic still applies. Return None to fall back to blockstate.

A project that has no such module simply gets blockstate behaviour; no options are shown.
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))


import importlib.util
import sys
from pathlib import Path

from engine import project as project_paths


def plugin_path() -> Path:
    """Where the project keeps its geometry plug-in. Overridable for tests."""
    return Path(getattr(project_paths, "geometry_plugin_path", None)
                or project_paths.ROOT / "artwork" / "index" / "studio_geometry.py")


_CACHE: dict[str, object] = {}


def plugin():
    path = plugin_path()
    key = str(path)
    if key in _CACHE:
        return _CACHE[key]
    module = None
    if path.is_file():
        name = "studio_geometry_plugin"
        spec = importlib.util.spec_from_file_location(name, path)
        if spec and spec.loader:
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
    _CACHE[key] = module
    return module


def describe(block_id: str) -> dict:
    module = plugin()
    if module is None or not hasattr(module, "describe"):
        return {}
    try:
        return module.describe(block_id) or {}
    except Exception:          # a broken plug-in must not take the studio down
        return {}


def plugin_mesh(block_id: str, state: str | None, options: dict) -> dict | None:
    module = plugin()
    if module is None or not hasattr(module, "mesh"):
        return None
    try:
        spec = module.mesh(block_id, state or "", dict(options or {}))
    except Exception:
        return None
    if not spec or not spec.get("elements"):
        return None
    return spec
