#!/usr/bin/env python3
"""Import the cheval mirror: a moving panel, a static strut, and the cells that hold them.

The panel (frame, glass, three ornaments) is one rigid body: it is rendered by the block
entity renderer so the tilt can change, and the reflection quad inherits that same
transform. Everything that does not move - the rear strut - stays in the block model.

Usage:
  python tools/deploy/prepare_mirror_models.py --drop-elements 5 \
      --drop-reason "element 5 sits a cell away at z=-16 and samples the empty 32x32 sheet"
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

BLOCK_ID = "mirror"
LAYERS = 2
COLUMNS = 1
ROWS = 1
PANEL = (0, 1, 2, 3)   # frame + three ornaments: they tilt together
STRUT = (4,)           # rear leg: stays put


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


def cell_of(element: dict, boxes) -> tuple[int, int, int]:
    """(column, layer, row) from the undeformed centre, floored per cell."""
    centre = []
    for axis in range(3):
        lo = float(element["from"][axis])
        hi = float(element["to"][axis])
        centre.append((lo + hi) * 0.5)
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


def check_footprint(model: dict, kept: set[int]) -> None:
    outside = []
    for index, element in enumerate(model.get("elements", [])):
        if index not in kept:
            continue
        column, layer, row = cell_of(element, None)
        if not (0 <= column < COLUMNS and 0 <= layer < LAYERS and 0 <= row < ROWS):
            outside.append((index, column, layer, row, element))
    if outside:
        lines = [f"  element {index}: cell (x {c}, y {l}, z {r}) outside {COLUMNS}x{LAYERS}x{ROWS}"
                 f"  from={e.get('from')} to={e.get('to')}"
                 for index, c, l, r, e in outside]
        raise SystemExit(
            "source elements lie outside the declared structure footprint:\n" + "\n".join(lines) + "\n"
            "Dropping a visible element is the artist's call, not the importer's: decide in "
            "design/mirror.md §9 and pass --drop-elements <index> with --drop-reason.")


def blockstate() -> dict:
    """Nothing for the cells to draw: both rigid bodies are drawn by the block entity renderer.

    The strut used to live here, which is why a tilted panel left it standing: a blockstate part
    cannot turn. An empty model keeps every state matched without drawing a second copy.
    """
    # multipart, not variants: this block carries LAYER/COLUMN/ROW as well, and a variants key that
    # names only "facing" leaves the other combinations unmatched ("Missing model for variant").
    parts = []
    for facing, rotation in (("north", 0), ("east", 90), ("south", 180), ("west", 270)):
        apply = {"model": f"pastoral_home:block/{BLOCK_ID}_empty"}
        if rotation:
            apply["y"] = rotation
        parts.append({"when": {"facing": facing}, "apply": apply})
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
    parser.add_argument("--drop-elements", default="", metavar="I[,I...]")
    parser.add_argument("--drop-reason", default="")
    args = parser.parse_args()
    dropped = {int(part) for part in args.drop_elements.split(",") if part.strip()}
    if dropped and not args.drop_reason.strip():
        raise SystemExit("--drop-elements needs --drop-reason so the decision is recorded")

    model = import_source()
    check_footprint(model, set(range(len(model["elements"]))) - dropped)
    if dropped:
        print(f"[mirror] dropping elements {sorted(dropped)}: {args.drop_reason}")

    # The importer names textures after the export it produced; the shipped files are named for what
    # they are. Without this remap the model refers to files that do not exist and the client logs
    # "Missing textures in model" and paints the mirror purple.
    texture_remap = {
        "pastoral_home:block/mirror_tex0": "pastoral_home:block/mirror_base",
        "pastoral_home:block/mirror_tex1": "pastoral_home:block/mirror_frame",
        "pastoral_home:block/mirror_tex0_particle": "pastoral_home:block/mirror_particle",
    }
    textures = {key: texture_remap.get(value, value) for key, value in model.get("textures", {}).items()}
    elements = model["elements"]
    panel = [copy.deepcopy(elements[i]) for i in PANEL if i not in dropped]
    strut = [shift(elements[i], 0.0, 0.0, 0.0) for i in STRUT if i not in dropped]

    # The artist drew the panel already leaning 10 degrees. Baking that lean makes the tilt mean
    # "degrees from upright about the bottom edge", and upright (0) is exactly the wall mount.
    upright = []
    for element in panel:
        flat = copy.deepcopy(element)
        flat.pop("rotation", None)
        upright.append(flat)

    # Both rigid bodies are rendered by the BER, so both move with the tilt.
    # Every block model needs a parent: without one the client cannot load the model and
    # `:validateModels` stops the build with MISSING_PARENT.
    parent = {"parent": "minecraft:block/block"}
    save(ASSETS / f"models/block/{BLOCK_ID}_panel.json",
         {**parent, "textures": textures, "elements": upright})
    save(ASSETS / f"models/block/{BLOCK_ID}_strut.json",
         {**parent, "textures": textures, "elements": strut})

    # The cells themselves draw nothing: an empty model keeps every state matched.
    save(ASSETS / f"models/block/{BLOCK_ID}_empty.json",
         {**parent, "textures": textures, "elements": []})

    save(ASSETS / f"models/block/{BLOCK_ID}_item.json",
         {**parent, "textures": textures, "elements": upright + strut})
    save(ASSETS / f"blockstates/{BLOCK_ID}.json", blockstate())
    save(ASSETS / f"items/{BLOCK_ID}.json", item_definition())

    for source, target in ((BUILD / "textures/mirror_tex1.png", "mirror_frame.png"),
                           (BUILD / "mirror_tex0.png", "mirror_base.png"),
                           (BUILD / "mirror_tex0_particle.png", f"{BLOCK_ID}_particle.png")):
        if source.is_file():
            shutil.copyfile(source, ASSETS / "textures/block" / target)
    for stale in (f"models/block/{BLOCK_ID}_l0.json", f"models/block/{BLOCK_ID}_l1.json",
                  f"models/block/{BLOCK_ID}_static.json"):
        stale_path = ASSETS / stale
        if stale_path.exists():
            stale_path.unlink()
    print(f"[mirror] panel {len(panel)} elements, static {len(strut)} elements")


if __name__ == "__main__":
    main()