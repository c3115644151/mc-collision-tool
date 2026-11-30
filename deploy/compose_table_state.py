#!/usr/bin/env python3
"""Resolve a seamless-table laying into one block model, straight from the shipped blockstate.

Why: the table is a multipart of base / legs / side strips / braces, and which parts appear depends
on the four connection properties of every cell. Reading the blockstate by eye (or reasoning about
it) is how the braces ended up drawn under every cell of a run. This tool evaluates the real
blockstate for a set of occupied cells, so a layout can be rendered with model.py preview and
compared against what the game will draw.

Usage:
    python tools/deploy/compose_table_state.py --rect 5x1 --out build/table_row5.json
    python tools/deploy/compose_table_state.py --cells 0,0 1,0 0,1 --out build/table_L.json

The cells are in block coordinates of one laying; the result is a single model with every cell
offset by 16 px, so a 2-block model lands in [-16, 32] and still renders.
"""
import argparse
import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "src/main/resources/assets/pastoral_home"
STATES = ASSETS / "blockstates"
MODELS = ASSETS / "models/block"


def parse_rect(text: str) -> set[tuple[int, int]]:
    width, _, height = text.partition("x")
    return {(x, z) for x in range(int(width)) for z in range(int(height) or int(width))}


def parse_cells(values: list[str]) -> set[tuple[int, int]]:
    cells = set()
    for value in values:
        x, _, z = value.partition(",")
        cells.add((int(x), int(z)))
    return cells


def connections(cells: set[tuple[int, int]], cell: tuple[int, int]) -> dict:
    x, z = cell
    return {"north": (x, z - 1) in cells, "south": (x, z + 1) in cells,
            "east": (x + 1, z) in cells, "west": (x - 1, z) in cells}


def matches(when: dict, props: dict, wood: str) -> bool:
    """The blockstate carries a "wood" key on every part; the laying itself does not."""
    for key, value in when.items():
        if key == "wood":
            if value != wood:
                return False
        elif props.get(key) != value:
            return False
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rect", help="WxH rectangle of tables, e.g. 5x1")
    parser.add_argument("--cells", nargs="*", help="explicit cells as x,z")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--wood", default="spruce", help="which wood variant to compose (default spruce)")
    args = parser.parse_args()

    cells = parse_rect(args.rect) if args.rect else parse_cells(args.cells or [])
    if not cells:
        raise SystemExit("give --rect WxH or --cells x,z ...")

    # One blockstate per wood: the wood is the block id, so the file name picks the species.
    state = json.loads((STATES / f"{args.wood}_seamless_table.json").read_text(encoding="utf-8"))
    merged = None
    for cell in sorted(cells, key=lambda value: (value[1], value[0])):
        props = connections(cells, cell)
        for part in state["multipart"]:
            if "when" in part and not matches(part["when"], props, args.wood):
                continue
            name = part["apply"]["model"].split("/")[-1]
            model = json.loads((MODELS / f"{name}.json").read_text(encoding="utf-8"))
            if merged is None:
                merged = {"parent": "minecraft:block/block",
                          "textures": copy.deepcopy(model["textures"]), "elements": []}
            for element in model["elements"]:
                moved = copy.deepcopy(element)
                moved["from"][0] = round(moved["from"][0] + cell[0] * 16.0, 6)
                moved["to"][0] = round(moved["to"][0] + cell[0] * 16.0, 6)
                moved["from"][2] = round(moved["from"][2] + cell[1] * 16.0, 6)
                moved["to"][2] = round(moved["to"][2] + cell[1] * 16.0, 6)
                # Rotated braces carry their pivot with them, or they swing around the origin
                # cell and read as parts floating next to the table.
                rotation = moved.get("rotation")
                if isinstance(rotation, dict) and "origin" in rotation:
                    rotation["origin"][0] = round(rotation["origin"][0] + cell[0] * 16.0, 6)
                    rotation["origin"][2] = round(rotation["origin"][2] + cell[1] * 16.0, 6)
                merged["elements"].append(moved)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(merged, ensure_ascii=False, indent=1) + "\n",
                         encoding="utf-8", newline="\n")
    print(f"{len(cells)} cell(s), {len(merged["elements"])} elements -> {args.out}")


if __name__ == "__main__":
    main()
