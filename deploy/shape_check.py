#!/usr/bin/env python3
"""Does the collision shape sit where the block's own model is drawn?

The tool cannot invent this answer - and it must not trust a block's name to decide. The one
comparison that is well defined is: for a given blockstate, the union of the drawn geometry (the
blockstate's own model, resolved through block_mesh) and the shape the game reports for that same
state (the runtime dump). A shape that reaches outside the drawn geometry puts a hitbox where
nothing is drawn; that is a contradiction inside the project, whoever wrote it.

Only states the dump carries can be checked, and only when the block is one cell: multi-cell pieces
draw whole pieces whose coordinates and the per-cell shapes are not in the same frame yet. Those are
counted and reported as skipped rather than compared wrongly.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

TOLERANCE = 1.0     # px; a shape may sit a sliver outside the bbox without meaning anything


def model_bbox(block: str, state: str | None) -> list[float] | None:
    from engine import mesh as block_mesh
    mesh = block_mesh.build_block_mesh(block, state) if state else block_mesh.build_block_mesh(block)
    quads = mesh.get("quads") or []
    if not quads:
        return None
    low = [min(point[axis] for quad in quads for point in quad["pos"]) for axis in range(3)]
    high = [max(point[axis] for quad in quads for point in quad["pos"]) for axis in range(3)]
    return low + high


def outside(shape_boxes: list[list[float]], bbox: list[float], tolerance: float = TOLERANCE) -> float:
    """How far the shapes reach outside the drawn box, in px (0 when they stay inside)."""
    reach = 0.0
    for box in shape_boxes:
        for axis in range(3):
            reach = max(reach, bbox[axis] - box[axis], box[axis + 3] - bbox[axis + 3])
    return max(0.0, reach)


def check(blocks: dict, tolerance: float = TOLERANCE) -> dict:
    findings, checked, skipped = [], 0, {}
    for full_id, entry in sorted(blocks.items()):
        block = full_id.split(":")[-1]
        if entry.get("layers"):
            skipped[block] = "多格（按层）"
            continue
        variants = entry.get("variants") or {}
        if not variants:
            reason = "状态超过 dump 上限" if (entry.get("states") or 0) > 1 else "只有默认形状"
            skipped[block] = reason
            continue
        for state, boxes in variants.items():
            if not boxes:
                continue
            bbox = model_bbox(block, state)
            if not bbox:
                skipped.setdefault(block, "模型没有几何")
                continue
            checked += 1
            over = outside(boxes, bbox, tolerance)
            if over > tolerance:
                shape_low = [min(box[axis] for box in boxes) for axis in range(3)]
                shape_high = [max(box[axis + 3] for box in boxes) for axis in range(3)]
                findings.append({
                    "class": "data-defect", "block": block, "state": state,
                    "detail": (f"碰撞伸到模型外 {over:.2f}px：形状 "
                               f"{[round(v, 2) for v in shape_low + shape_high]}，"
                               f"模型包围盒 {[round(v, 2) for v in bbox]}"),
                    "over": round(over, 2),
                })
    return {"checked": checked, "findings": findings,
            "skipped": {k: v for k, v in sorted(skipped.items())}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shapes", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--tolerance", type=float, default=TOLERANCE)
    args = parser.parse_args(argv)

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from engine import project as project_paths  # noqa: E402

    shapes_path = args.shapes or project_paths.ROOT / "build" / "index" / "shapes_runtime.json"
    out = args.out or project_paths.ROOT / "build" / "shape_report.json"
    data = json.loads(Path(shapes_path).read_text(encoding="utf-8"))
    report = check(data.get("blocks") or {}, args.tolerance)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"shape report: {out}")
    print(f"  checked states: {report['checked']}, outside the model: {len(report['findings'])}")
    for item in report["findings"][:20]:
        print(f"  [{item['class']}] {item['block']} {item['state']}: {item['detail']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
