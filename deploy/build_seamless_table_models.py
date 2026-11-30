#!/usr/bin/env python3
"""Build the seamless table multipart models from the artist's modified bbmodel export.

Source: tools/deploy/model_sources/furniture/seamless_table_modified.bbmodel, imported to a single
block-model JSON with one shared 64x64 atlas (15 elements):

    0..3   four corner legs (NE, SE, NW, SW) -- unchanged from the collision boxes
    4,5    north crossed braces (rot z -45/+45)
    6,7    south crossed braces
    8,9    west crossed braces  (rot x +/-45)
    10,11  east crossed braces
    12     left tabletop strip  (x 0..4)   -> west edge
    13     right tabletop strip (x 12..16) -> east edge
    14     full tabletop        (x 0..16)  -> always visible base

Blockstate multipart mapping (each apply key matches a table_*.json):
    base            : full tabletop, always drawn
    leg_{ne,se,nw,sw}: only when that corner edge pair is exposed
    edge_west/east  : the tabletop side strip (when west/east=false)
    brace_north     : north crossed braces, only where the table also has a leg on that side
    brace_south     : south crossed braces, same rule
    brace_west      : west crossed braces, same rule
    brace_east      : east crossed braces, same rule

The braces are gussets for the legs, so they follow the leg rule rather than the edge rule: a run
of tables keeps legs at its two ends only, and drawing an X under every cell of the run would hang
them off nothing. The blockstate asks for a brace when its side is exposed AND the neighbouring
cell at one end of that side is empty, which is exactly where the leg is.

The left/right strips are lifted by a hair so they deterministically own the top surface over the
full slab instead of z-fighting, exactly as the old flat edge decals did.
"""
import argparse
import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "src/main/resources/assets/pastoral_home/models/block"

LEGS = {"ne": 0, "se": 1, "nw": 2, "sw": 3}
FULL_TOP = 14
STRIPS = {"west": 12, "east": 13}
# Order matches the delivery so the item model's element sequence stays byte-stable.
BRACES = {
    "west":  [8, 9],
    "east":  [10, 11],
    "north": [4, 5],
    "south": [6, 7],
}
LIFT = 0.005
INSET = 0.002
TEX = "pastoral_home:block/table_tex0"


def write(path: Path, data: dict) -> None:
    # LF, matching .gitattributes; Windows text mode would leave the tree dirty on every rebuild.
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
                    newline="\n")


def retint(element: dict) -> dict:
    out = copy.deepcopy(element)
    for face in out.get("faces", {}).values():
        face["texture"] = "#bb_texture_0"
    return out


def lifted(element: dict, dy: float) -> dict:
    out = copy.deepcopy(element)
    out["from"][1] = round(out["from"][1] + dy, 6)
    out["to"][1] = round(out["to"][1] + dy, 6)
    return out


def inset_z(element: dict, dz: float) -> dict:
    """Pull a strip off the full slab's north/south faces.

    A strip lifted only in y still shares its side faces with the slab underneath, and two coplanar
    faces flicker; the corner the artist noticed was exactly that shared plane.
    """
    out = copy.deepcopy(element)
    out["from"][2] = round(out["from"][2] + dz, 6)
    out["to"][2] = round(out["to"][2] - dz, 6)
    return out


def centre(element: dict, axis: int) -> float:
    return (float(element["from"][axis]) + float(element["to"][axis])) * 0.5


def shell(source: dict, elements: list, particle: str) -> dict:
    model = copy.deepcopy(source)
    model["textures"] = {"bb_texture_0": TEX, "particle": particle}
    model["elements"] = elements
    model.pop("groups", None)
    return model


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path, help="Imported full table model JSON (15 elements)")
    parser.add_argument("output_dir", type=Path, help="Destination for table_*.json models")
    args = parser.parse_args()

    source = json.loads(args.model.read_text(encoding="utf-8"))
    elements = source.get("elements")
    if not isinstance(elements, list) or len(elements) != 15:
        raise SystemExit(f"expected 15 table elements, got {len(elements) if elements else 0}")
    args.output_dir.mkdir(parents=True, exist_ok=True)

    # Always-visible full tabletop.
    base = shell(source, [retint(elements[FULL_TOP])], "pastoral_home:block/table_base_particle")
    write(args.output_dir / "table_base.json", base)

    for name, idx in LEGS.items():
        write(args.output_dir / f"table_leg_{name}.json",
              shell(source, [retint(elements[idx])], f"pastoral_home:block/table_leg_{name}_particle"))

    for edge, strip in STRIPS.items():
        write(args.output_dir / f"table_edge_{edge}.json",
              shell(source, [inset_z(lifted(retint(elements[strip]), LIFT), INSET)],
                    f"pastoral_home:block/table_edge_{edge}_particle"))

    # Braces are a separate model from the side strip: the strip belongs to the exposed edge, the
    # crossed braces belong to the leg at that side's end, and the two conditions differ once two
    # tables are joined into a run. Each brace group keeps its own particle tile, like every other
    # model in the pack (the particle normaliser derives it from this reference).
    # One crossed pair per side is a St Andrew's cross between the two legs of that side. In a run
    # only the outer corners keep legs, so drawing the whole cross leaves half of it hanging under a
    # corner with nothing to hold it. Split each cross into its two halves: every half is a knee
    # brace from one corner, and a corner draws exactly the halves that point at it - two, one from
    # each of its sides, which is the same corner the leg itself uses.
    corners: dict[str, list[int]] = {"ne": [], "nw": [], "se": [], "sw": []}
    for index in BRACES["north"]:
        corners["ne" if centre(elements[index], 0) > 8.0 else "nw"].append(index)
    for index in BRACES["south"]:
        corners["se" if centre(elements[index], 0) > 8.0 else "sw"].append(index)
    for index in BRACES["east"]:
        corners["se" if centre(elements[index], 2) > 8.0 else "ne"].append(index)
    for index in BRACES["west"]:
        corners["sw" if centre(elements[index], 2) > 8.0 else "nw"].append(index)
    for corner, indices in corners.items():
        write(args.output_dir / f"table_brace_{corner}.json",
              shell(source, [retint(elements[i]) for i in sorted(indices)],
                    f"pastoral_home:block/table_brace_{corner}_particle"))

    # Inventory / legacy full model: everything drawn, strips lifted to avoid z-fighting.
    item_elements = [retint(elements[FULL_TOP])]
    item_elements += [inset_z(lifted(retint(elements[i]), LIFT), INSET) for i in [12, 13]]
    item_elements += [retint(elements[i]) for i in [0, 1, 2, 3]]
    item_elements += [retint(elements[i]) for indices in BRACES.values() for i in indices]
    write(args.output_dir / "table_item.json",
          shell(source, item_elements, "pastoral_home:block/table_item_particle"))
    write(args.output_dir / "table.json",
          shell(source, item_elements, "pastoral_home:block/table_particle"))

    print("Built tabletop, 4 legs, 2 side strips, 4 corner brace groups, item and legacy models.")


if __name__ == "__main__":
    main()
