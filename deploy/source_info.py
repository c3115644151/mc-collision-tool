#!/usr/bin/env python3
"""What a .bbmodel actually contains, without opening Blockbench.

The native viewport is the visual authority; this is the structural one. Before rebuilding a model
or arguing about its uv, read the source: how many elements, which faces sample which window, which
sheet they point at, how much of that sheet is opaque, and whether an element is written back-to-
front (a negative-size shell).

Usage: python -m mcmodel source-info --source path/to/model.bbmodel [--json]
"""
from __future__ import annotations

import argparse
import base64
import io
import json
from pathlib import Path


def load(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def textures(model: dict) -> list[dict]:
    """Decoded size and opaque share of each embedded sheet."""
    out = []
    for index, entry in enumerate(model.get("textures") or []):
        raw = entry.get("source") or ""
        size, opaque, total = None, None, None
        if raw:
            try:
                from PIL import Image

                data = base64.b64decode(raw.split(",", 1)[-1])
                image = Image.open(io.BytesIO(data)).convert("RGBA")
                size = list(image.size)
                pixels = list(image.get_flattened_data())
                total = len(pixels)
                opaque = sum(1 for px in pixels if px[3] > 127)
            except Exception:
                pass
        out.append({"index": index, "name": entry.get("name"), "uv": [entry.get("uv_width"), entry.get("uv_height")],
                    "file": entry.get("source") and "embedded", "size": size,
                    "opaque": opaque, "pixels": total})
    return out


def element_summary(entry: dict) -> dict:
    low, high = entry.get("from") or [0, 0, 0], entry.get("to") or [0, 0, 0]
    inverted = [axis for axis, (a, b) in zip("xyz", zip(low, high)) if b < a]
    faces = {name: (data.get("uv"), data.get("texture")) for name, data in (entry.get("faces") or {}).items()}
    return {"name": entry.get("name"), "from": low, "to": high,
            "size": [round(b - a, 4) for a, b in zip(low, high)],
            "inverted_axes": inverted, "rotation": entry.get("rotation"), "faces": faces}


def summarise(model: dict) -> dict:
    elements = [element_summary(e) for e in (model.get("elements") or [])]
    return {
        "name": model.get("name"),
        "format": (model.get("meta") or {}).get("format"),
        "resolution": (model.get("resolution") or {}).get("width"),
        "elements": elements,
        "textures": textures(model),
        "outliner_groups": len(model.get("outliner") or []),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--json", action="store_true", help="print the full structure")
    args = parser.parse_args()
    data = summarise(load(args.source))
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    print(f"{data['name']} · format={data['format']} · resolution={data['resolution']}")
    print(f"  elements {len(data['elements'])}")
    for element in data["elements"]:
        where = ", ".join(element["inverted_axes"]) or "-"
        rotation = "yes" if element.get("rotation") else "no"
        print(f"    {element['name']}: from {element['from']} to {element['to']} "
              f"size {element['size']} inverted[{where}] rotation {rotation}")
        for face, (uv, ref) in element["faces"].items():
            print(f"        {face}: uv {uv} texture {ref}")
    for sheet in data["textures"]:
        share = f"{sheet['opaque']}/{sheet['pixels']}" if sheet["pixels"] else "?"
        print(f"  texture {sheet['index']} {sheet['name']} uv {sheet['uv']} size {sheet['size']} opaque {share}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
