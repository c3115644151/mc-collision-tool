#!/usr/bin/env python3
"""Which texture pixels does each face of a model sample?

The question this answers: "this face looks white or odd in the preview -- is the renderer wrong,
or is that what the model says?" It walks the model's elements, maps each face's uv the same way
the renderer does (block_mesh.uv_corners), and reports the texture rectangle it lands on plus how
much of it is near-white. A pale rectangle is a fact about the asset, not a renderer bug.

    python tools/deploy/uv_probe.py --model namespace:block/name
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import mesh as bm  # noqa: E402
from PIL import Image  # noqa: E402

PALE = 225  # every channel at least this bright: the "white" people report


def face_rect(face_data: dict, rect: tuple[int, int, int, int],
              atlas: tuple[int, int]) -> tuple[int, int, int, int]:
    """The texture rectangle a face samples, in atlas pixels."""
    uvs = bm.uv_corners(face_data, rect, atlas)
    xs = [u * atlas[0] for u, _ in uvs]
    ys = [v * atlas[1] for _, v in uvs]
    return int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))


def pale_share(image: Image.Image, rect: tuple[int, int, int, int]) -> float:
    x0, y0, x1, y1 = rect
    pixels = image.load()
    pale = 0
    total = 0
    for y in range(max(0, y0), min(max(y0 + 1, y1), image.height)):
        for x in range(max(0, x0), min(max(x0 + 1, x1), image.width)):
            pixel = pixels[x, y]
            total += 1
            if pixel[3] > 127 and min(pixel[:3]) >= PALE:
                pale += 1
    return pale / total if total else 0.0


def probe(model_id: str, threshold: float = 0.2) -> dict:
    model = bm.load_model(model_id)
    atlas_image, rects, atlas_size = bm.atlas_for(model)
    if atlas_image is None:
        return {"model": model_id, "faces": [], "pale": [], "note": "model has no packed textures"}
    result = {"model": model_id, "atlas": list(atlas_size), "faces": [], "pale": []}
    for index, element in enumerate(model.get("elements") or []):
        for face, face_data in (element.get("faces") or {}).items():
            ref = bm.resolve_ref(model.get("textures") or {}, face_data.get("texture", ""))
            if ref is None or ref not in rects:
                continue
            rect = face_rect(face_data, rects[ref], atlas_size)
            share = pale_share(atlas_image, rect)
            row = {"element": index, "face": face, "uv": face_data.get("uv"), "texture": ref,
                   "rect": list(rect), "pale": round(share, 3)}
            result["faces"].append(row)
            if share >= threshold:
                result["pale"].append(row)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True,
                        help="model id as namespace:block/name")
    parser.add_argument("--threshold", type=float, default=0.2,
                        help="report faces at least this pale")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    report = probe(args.model, args.threshold)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    print(f"{report['model']}: {len(report['faces'])} face(s), atlas {report['atlas']}")
    for row in report["pale"]:
        print(f"  element {row['element']:2d} {row['face']:5s} uv {row['uv']} -> texture px"
              f" {row['rect']}  pale {row['pale']:.0%}  ({row['texture']})")
    if not report["pale"]:
        print("  no face samples a pale region")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
