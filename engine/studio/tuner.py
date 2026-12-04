"""碰撞台的服务端入口：把列表与每个状态的盒子/网格算进缓存，然后起 HTTP 服务。

页面与 JSON 端点本身在 engine/studio/server.py；这里只做一件事——让点第一个方块时不用再等
那 8 秒。入口壳在 deploy/collision_tuner.py。
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
from http.server import ThreadingHTTPServer

from engine.studio import artifacts, paths
from engine.studio.artifacts import artifact_names
from engine.studio.cache import cached
from engine.studio.payload import block_payload, blocks_payload, mesh_payload
from engine.studio.server import Handler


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