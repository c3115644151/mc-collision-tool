"""Access to the block index the studio reads (shapes keyed by block id)."""
from __future__ import annotations

import json

from engine import project as project_paths

_SHAPES_CACHE = None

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


def normalise_state(key: str | None) -> str:
    """Prop pairs sorted, so "pose=open,facing=north" matches "facing=north,pose=open".

    Java dumps the key in the block's property order, the studio's override keys come from the
    blockstate json: same pairs, not always the same order.
    """
    parts = [part.strip() for part in (key or "").split(",") if part.strip()]
    return ",".join(sorted(parts))
