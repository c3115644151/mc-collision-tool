"""The studio payload cache: cleared by generation or by block."""
from __future__ import annotations

import threading

_CACHE_LOCK = threading.Lock()
_CACHE_GEN = [0]           # 任何写操作 +1；缓存按代失效
_PAYLOAD_CACHE: dict[tuple, tuple] = {}
def invalidate_cache(block: str | None = None) -> None:
    """保存/重置/求解都会改变盒子或模型，之后的相关缓存不再可信。

    只改一个方块时只丢它的条目：整表重建要 8 s，而列表里 116 行有 115 行没变。
    """
    with _CACHE_LOCK:
        if block is None:
            _CACHE_GEN[0] += 1
            _PAYLOAD_CACHE.clear()
            return
        for key in [k for k in _PAYLOAD_CACHE if len(k) > 1 and k[1] == block]:
            _PAYLOAD_CACHE.pop(key, None)
def cached(key: tuple, build):
    """记住一份 payload；命中就省掉整棵变体树的重算（冷启 0.2–1.3 s，暖 0.05–0.2 s）。"""
    with _CACHE_LOCK:
        generation = _CACHE_GEN[0]
        hit = _PAYLOAD_CACHE.get(key)
    if hit and hit[0] == generation:
        return hit[1]
    value = build()
    with _CACHE_LOCK:
        if _CACHE_GEN[0] == generation:      # 构建期间被人清掉了就别写回旧值
            _PAYLOAD_CACHE[key] = (generation, value)
    return value
