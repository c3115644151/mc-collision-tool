#!/usr/bin/env python3
"""Store the piano item geometry once and let each species be a texture swap.

Every piano item model used to inline the same 36 elements and display block; at twelve species that
was twelve copies of identical geometry. The base model keeps the geometry and the display, each
species keeps only its two textures. Run from install_piano_species after the cells are renamed.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "src/main/resources/assets/pastoral_home/models/block"
BASE = MODELS / "piano_item_base.json"
WOODS = ("spruce", "oak", "birch", "dark_oak", "acacia", "cherry", "jungle", "mangrove",
         "crimson", "warped", "pale_oak", "bamboo")


def write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
                    newline="\n")


def main() -> None:
    reference = MODELS / "piano_oak_item.json"
    if not reference.is_file():
        raise SystemExit(f"{reference.name} is missing; run the piano installer first")
    source = json.loads(reference.read_text(encoding="utf-8"))
    if source.get("elements"):
        write(BASE, {"parent": source.get("parent", "minecraft:block/block"),
                     "textures": {"bb_texture_0": "pastoral_home:block/piano_oak",
                                  "particle": "pastoral_home:block/piano_particle_oak"},
                     "display": source.get("display", {}),
                     "elements": source["elements"]})
    elif not BASE.is_file():
        raise SystemExit("neither an inline geometry nor piano_item_base.json is present")
    lifted = 0
    for wood in WOODS:
        path = MODELS / f"piano_{wood}_item.json"
        if not path.is_file():
            continue
        model = json.loads(path.read_text(encoding="utf-8"))
        if "elements" in model:
            lifted += model["elements"].__len__()
        write(path, {"parent": "pastoral_home:block/piano_item_base",
                     "textures": {"bb_texture_0": f"pastoral_home:block/piano_{wood}",
                                  "particle": f"pastoral_home:block/piano_particle_{wood}"}})
    print("piano item base written; %d species reduced to texture swaps" % len(WOODS))


if __name__ == "__main__":
    main()