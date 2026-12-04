
#!/usr/bin/env python3
"""Every collision box must sit on the model it belongs to.

The studio draws both, so a box far from the geometry is the one defect a user can see without
knowing anything about Java. This walks every block and every representative state, splits the
model and the boxes into the same cells, and reports the cells where the two do not touch.

    python -m mcmodel collision-audit [--only A,B] [--json build/audit.json]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import mesh  # noqa: E402
from engine.studio.cells import cell_offset_of, model_span
from engine.studio.payload import block_payload, index_blocks, mesh_payload

TOLERANCE = 4.0   # px, 四分之一格；再远就是"红框和模型分家"而不是描边误差


def cell_of(point) -> tuple[int, int, int]:
    return (int(point[0] // 16), int(point[1] // 16), int(point[2] // 16))


def model_cells(quads) -> dict[tuple[int, int, int], list[float]]:
    """Bucket the model into cells by every cell a quad overlaps.

    Bucketing by centroid alone misses the quad that spans a cell boundary: the box on the other
    side of that boundary then looks like it has no model under it, which is a false alarm - the
    geometry is right there, just filed in the neighbouring cell.
    """
    cells: dict[tuple[int, int, int], list[float]] = {}
    for quad in quads:
        lo = [min(p[axis] for p in quad["pos"]) for axis in range(3)]
        hi = [max(p[axis] for p in quad["pos"]) for axis in range(3)]
        for x in range(int(lo[0] // 16), int(max(hi[0], lo[0] + 1e-6) // 16) + 1):
            for y in range(int(lo[1] // 16), int(max(hi[1], lo[1] + 1e-6) // 16) + 1):
                for z in range(int(lo[2] // 16), int(max(hi[2], lo[2] + 1e-6) // 16) + 1):
                    box = cells.setdefault((x, y, z), [1e9, 1e9, 1e9, -1e9, -1e9, -1e9])
                    for axis in range(3):
                        box[axis] = min(box[axis], lo[axis])
                        box[axis + 3] = max(box[axis + 3], hi[axis])
    return cells


def box_cells(cells: dict[str, list], offsets: dict | None = None,
              local: bool = False) -> dict[tuple[int, int, int], list[float]]:
    """Lift every box to world coordinates (or keep it in its own block when local=True)."""
    out: dict[tuple[int, int, int], list[float]] = {}
    for key, boxes in cells.items():
        off = (0, 0, 0) if local else tuple((offsets or {}).get(key) or cell_offset_of(key))
        for b in boxes:
            lo = cell_of((b[0] + off[0], b[1] + off[1], b[2] + off[2]))
            hi = cell_of((max(b[0], b[3] - 1e-6) + off[0], max(b[1], b[4] - 1e-6) + off[1],
                          max(b[2], b[5] - 1e-6) + off[2]))
            for x in range(lo[0], hi[0] + 1):
                for y in range(lo[1], hi[1] + 1):
                    for z in range(lo[2], hi[2] + 1):
                        agg = out.setdefault((x, y, z), [1e9, 1e9, 1e9, -1e9, -1e9, -1e9])
                        agg[0] = min(agg[0], b[0] + off[0])
                        agg[1] = min(agg[1], b[1] + off[1])
                        agg[2] = min(agg[2], b[2] + off[2])
                        agg[3] = max(agg[3], b[3] + off[0])
                        agg[4] = max(agg[4], b[4] + off[1])
                        agg[5] = max(agg[5], b[5] + off[2])
    return out


def gap(a: list[float], b: list[float]) -> float:
    total = 0.0
    for axis in range(3):
        d = max(0.0, max(a[axis], b[axis]) - min(a[axis + 3], b[axis + 3]))
        total += d * d
    return total ** 0.5


def audit_state(name: str, state: str | None) -> list[dict]:
    payload = block_payload(name, state)
    cells = payload.get("cells") or {}
    if not cells:
        return []
    # 一件家具一个模型（模型跨格）时，九个格子都属于这一件，盒子要和整件模型比；
    # 一墙一格的东西（镜子/画/挂牌）每个状态各自一格，模型只覆盖它自己那格，
    # 拿别的格的盒子来比模型只会造出假警报。
    span = model_span(name) or (0, 0, 0)
    # 竖向 22 像素高不是跨格，是模型本身高；跨格只看水平两轴。
    multi_cell = max(span[0], span[2]) > 16.0 + 1e-6
    if not multi_cell:
        own = (payload.get("cellStates") or {})
        keep = {k: v for k, v in cells.items() if own.get(k) == payload.get("state")}
        if keep:
            cells = keep
    mesh = mesh_payload(name, payload.get("state"), assemble=True)
    if mesh.get("entityOnly"):
        # 本体由方块实体渲染器画（镜面、分件等）。blockstate 里只剩占位或静态框，
        # 拿它比盒子会把"渲染器画的格"误报成"模型缺失"。
        return [{"block": name, "state": payload.get("state"), "cell": None, "gap": None,
                 "kind": "entity-drawn"}]
    quads = mesh.get("quads") or []
    if not quads:
        return [{"block": name, "state": payload.get("state"), "cell": None, "gap": None,
                 "kind": "no-model"}]
    models = model_cells(quads)
    # 单格方块：每个状态各自一格，模型是同一份，所以盒子留在自己的格内坐标里跟模型比。
    boxes = box_cells(cells, payload.get("cellOffsets") or {}, local=not multi_cell)
    problems = []
    invisible = 0
    for key, agg in boxes.items():
        near = models.get(key)
        if near is None:
            # 这一格没有模型：多格件只有锚点那一格画模型，别的格是纯碰撞格（游戏里不可见）。
            # 这是设计，不是"盒子飞了"——单独计数，别混进缺陷。
            invisible += 1
            continue
        g = gap(agg, near)
        if g > TOLERANCE:
            problems.append({"block": name, "state": payload.get("state"), "cell": list(key),
                             "gap": round(g, 1), "kind": "detached"})
    if invisible:
        problems.append({"block": name, "state": payload.get("state"), "cell": None, "gap": None,
                         "kind": f"invisible-cells {invisible}"})
    return problems


def main(argv=None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", default="")
    parser.add_argument("--json", type=Path, default=None)
    parser.add_argument("--all-states", action="store_true",
                        help="walk every variant row instead of the default state")
    args = parser.parse_args(argv)

    from engine.studio import index as block_index

    internal = block_index.internal_blocks()
    names = [n for n in sorted(index_blocks())
             if n.split(":")[-1] in (args.only.split(",") if args.only else [n.split(":")[-1]])
             and n not in internal and n.split(":")[-1] not in internal]
    problems: list[dict] = []
    checked = 0
    for name in names:
        states = [None]
        if args.all_states:
            try:
                entry = block_payload(name)
            except Exception as exc:  # noqa: BLE001
                text = str(exc)
                problems.append({"block": name, "state": None, "cell": None, "gap": None,
                                 "kind": "no-artifact" if "no artifact" in text else f"error: {text}"})
                continue
            states = [row.get("state") for row in (entry.get("variants") or []) if row.get("state")] or [None]
        for state in states:
            try:
                found = audit_state(name, state)
            except Exception as exc:  # noqa: BLE001
                text = str(exc)
                # 没有求解工件不是"碰撞错位"：那是这条方块还没被本工程的求解器覆盖
                # （别的会话直接手写的方块就是这样）。单独记，不计入缺陷。
                kind = "no-artifact" if "no artifact" in text else f"error: {text}"
                problems.append({"block": name, "state": state, "cell": None, "gap": None,
                                 "kind": kind})
                continue
            checked += 1
            problems.extend(found)
    # "问题 38" 会让人以为有 38 处错位：把"缺陷"和"记账"分开念，缺陷才决定退出码。
    notes = {"invisible-cells", "no-artifact", "entity-drawn"}
    # 记账类 kind 后面带计数（"invisible-cells 21"），按首词归类。
    defects = [row for row in problems if row["kind"].split()[0] not in notes]
    counted = [row for row in problems if row["kind"].split()[0] in notes]
    print(f"checked {checked} states over {len(names)} blocks · "
          f"defects {len(defects)} · notes {len(counted)}")
    for row in problems[:40]:
        print(f"  {row['block']} {row['state']} cell {row['cell']} {row['kind']} gap {row['gap']}")
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(problems, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if defects else 0


if __name__ == "__main__":
    raise SystemExit(main())
