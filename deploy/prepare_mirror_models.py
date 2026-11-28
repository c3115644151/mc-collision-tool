#!/usr/bin/env python3
"""Import the cheval mirror and split it into a 2-layer, 1-column structure.

The source is one tilted panel (frame + painted "reflection" on its north face), three
top ornaments, a rear strut, and one element that sits outside the footprint. That last
one is not ours to guess about: the generator refuses to install the model until someone
says what it is (--drop-elements with a reason, or fix the source).
"""
from __future__ import annotations

import argparse
import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "src/main/resources/assets/pastoral_home"
SOURCE = ROOT / "tools/deploy/model_sources/mirror/mirror.bbmodel"
BUILD = ROOT / "build/mirror_models"
IMPORTER = ROOT / "tools/deploy/import_java_block_bbmodel.py"

LAYERS = 2      # y: 0..32 -> two blocks tall
COLUMNS = 1     # x: 0..16
ROWS = 1        # z: 2..14.73
BLOCK_ID = "mirror"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def import_source() -> dict:
    BUILD.mkdir(parents=True, exist_ok=True)
    model_out = BUILD / "mirror_raw.json"
    subprocess.run(
        [sys.executable, str(IMPORTER), str(SOURCE),
         "--model-out", str(model_out),
         "--texture-out", str(BUILD / "mirror_tex0.png"),
         "--texture-dir", str(BUILD / "textures"),
         "--texture-prefix", "mirror",
         "--texture-name", "mirror_tex0"],
        check=True,
    )
    return load(model_out)


def cell_of(element: dict) -> tuple[int, int, int]:
    """(column, layer, row) from the element's undeformed centre, floored per cell."""
    centre = [(float(element[p][axis]) + 0.0) for p in ()]  # placeholder, replaced below
    centre = [None, None, None]
    for point in ("from", "to"):
        for axis in range(3):
            value = float(element[point][axis])
            centre[axis] = value if centre[axis] is None else (centre[axis] + value) * 0.5
    return (int(centre[0] // 16.0), int(centre[1] // 16.0), int(centre[2] // 16.0))


def shift(element: dict, dx: float, dy: float, dz: float) -> dict:
    fragment = copy.deepcopy(element)
    for point in ("from", "to"):
        fragment[point][0] = round(float(fragment[point][0]) - dx, 6)
        fragment[point][1] = round(float(fragment[point][1]) - dy, 6)
        fragment[point][2] = round(float(fragment[point][2]) - dz, 6)
    rotation = fragment.get("rotation")
    if rotation and rotation.get("origin"):
        rotation["origin"][0] = round(float(rotation["origin"][0]) - dx, 6)
        rotation["origin"][1] = round(float(rotation["origin"][1]) - dy, 6)
        rotation["origin"][2] = round(float(rotation["origin"][2]) - dz, 6)
    return fragment


def build_layers(model: dict, dropped: set[int]) -> dict[tuple[int, int, int], list[dict]]:
    cells: dict[tuple[int, int, int], list[dict]] = {}
    outside = []
    for index, element in enumerate(model.get("elements", [])):
        if index in dropped:
            continue
        column, layer, row = cell_of(element)
        if not (0 <= column < COLUMNS and 0 <= layer < LAYERS and 0 <= row < ROWS):
            outside.append((index, column, layer, row, element))
            continue
        fragment = shift(element, 16.0 * column, 16.0 * layer, 16.0 * row)
        local = [float(value) for point in ("from", "to") for value in fragment[point]]
        if any(value < -16.0001 or value > 32.0001 for value in local):
            raise SystemExit(
                f"element {index} does not fit a cell-local model after slicing: {local}\n"
                "A rotated element that crosses the cell border cannot be cut by this tool; "
                "either bake the rotation or accept the overhang, but decide it in the design doc.")
        fragment["_source_index"] = index
        cells.setdefault((column, layer, row), []).append(fragment)
    if outside:
        lines = [f"  element {index}: cell (x {c}, y {l}, z {r}) is outside the "
                 f"{COLUMNS}x{LAYERS}x{ROWS} footprint  from={e.get('from')} to={e.get('to')}"
                 for index, c, l, r, e in outside]
        raise SystemExit(
            "source elements lie outside the declared structure footprint:\n" + "\n".join(lines) + "\n"
            "The import rule forbids dropping visible elements by guessing at their purpose. "
            "Decide in design/mirror.md §7, then pass --drop-elements <index> to install.")
    return cells


def blockstate() -> dict:
    parts = []
    for facing, rotation in (("north", 0), ("east", 90), ("south", 180), ("west", 270)):
        for layer in range(LAYERS):
            apply = {"model": f"pastoral_home:block/{BLOCK_ID}_l{layer}"}
            if rotation:
                apply["y"] = rotation
            parts.append({"when": {"facing": facing, "layer": str(layer)}, "apply": apply})
    return {"multipart": parts}


def item_definition() -> dict:
    model = f"pastoral_home:block/{BLOCK_ID}_item"
    return {"model": {
        "type": "minecraft:select",
        "property": "minecraft:display_context",
        "cases": [{"when": "gui", "model": {"type": "minecraft:model", "model": model}}],
        "fallback": {"type": "minecraft:model", "model": model},
    }}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drop-elements", default="", metavar="I[,I...]",
                        help="source element indices to leave out; requires --drop-reason")
    parser.add_argument("--drop-reason", default="",
                        help="why those elements are left out (goes into the design doc)")
    args = parser.parse_args()
    dropped = {int(part) for part in args.drop_elements.split(",") if part.strip()}
    if dropped and not args.drop_reason.strip():
        raise SystemExit("--drop-elements needs --drop-reason so the decision is recorded")
    if dropped:
        print(f"[mirror] dropping elements {sorted(dropped)}: {args.drop_reason}")

    model = import_source()
    cells = build_layers(model, dropped)
    textures = model.get("textures", {})

    for layer in range(LAYERS):
        elements = cells.get((0, layer, 0), [])
        save(ASSETS / f"models/block/{BLOCK_ID}_l{layer}.json",
             {"textures": textures, "elements": elements})

    everything = [shift(element, 0.0, 0.0, 0.0) for element in model["elements"]
                  if model["elements"].index(element) not in dropped]
    everything = [element for element in everything]
    save(ASSETS / f"models/block/{BLOCK_ID}_item.json", {"textures": textures, "elements": everything})
    save(ASSETS / f"blockstates/{BLOCK_ID}.json", blockstate())
    save(ASSETS / f"items/{BLOCK_ID}.json", item_definition())

    for source, target in ((BUILD / "textures/mirror_tex1.png", "mirror_frame.png"),
                           (BUILD / "mirror_tex0.png", "mirror_base.png"),
                           (BUILD / "mirror_tex0_particle.png", f"{BLOCK_ID}_particle.png")):
        if source.is_file():
            shutil.copyfile(source, ASSETS / "textures/block" / target)
    print(f"[mirror] wrote {LAYERS} cell models, blockstate, item definition and textures")


if __name__ == "__main__":
    main()
