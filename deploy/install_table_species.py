#!/usr/bin/env python3
"""Install the delivered seamless-table colourways.

The artist re-delivered the table per wood: eleven models, all with the same fifteen cubes, each
carrying a finished 64 px atlas. Nothing is recoloured here. The geometry is stored once as the
neutral table_<part>.json set (split from the delivered model), and every wood is a texture swap of
it, so a change to the shape still has one home.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "src/main/resources/assets/dwelling_craft"
MODELS = ASSETS / "models/block"
TEXTURES = ASSETS / "textures/block"
INCOMING = ROOT / "artwork/deliveries/tables"
IMPORT = ROOT / "build/tables_import"

NAMES = {
    "橡木": "oak", "云杉木": "spruce", "白桦木": "birch", "丛林木": "jungle", "金合欢木": "acacia",
    "深色橡木": "dark_oak", "樱花木": "cherry", "红木": "mangrove", "绯红木": "crimson",
    "诡异木": "warped", "苍白木": "pale_oak",
}
PARTS = ("base", "leg_ne", "leg_se", "leg_nw", "leg_sw", "brace_ne", "brace_se", "brace_nw",
         "brace_sw", "edge_west", "edge_east")


def write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
                    newline="\n")


def import_one(chinese: str, wood: str) -> dict:
    out_model = IMPORT / f"{wood}.json"
    subprocess.run([sys.executable, str(ROOT / "tools/deploy/import_java_block_bbmodel.py"),
                    str(INCOMING / f"{chinese}拼接桌.bbmodel"),
                    "--model-out", str(out_model),
                    "--texture-out", str(TEXTURES / f"table_tex0_{wood}.png"),
                    "--texture-name", f"table_tex0_{wood}"], check=True, stdout=subprocess.DEVNULL)
    return json.loads(out_model.read_text(encoding="utf-8"))


def main() -> None:
    IMPORT.mkdir(parents=True, exist_ok=True)
    first = None
    woods = []
    for chinese, wood in NAMES.items():
        model = import_one(chinese, wood)
        woods.append((wood, model))
        if first is None:
            first = model
    write(IMPORT / "neutral.json", first)
    subprocess.run([sys.executable, str(ROOT / "tools/deploy/build_seamless_table_models.py"),
                    str(IMPORT / "neutral.json"), str(MODELS)], check=True, stdout=subprocess.DEVNULL)
    for wood, _model in woods:
        for part in PARTS:
            write(MODELS / f"table_{wood}_{part}.json",
                  {"parent": f"dwelling_craft:block/table_{part}",
                   "textures": {"bb_texture_0": f"dwelling_craft:block/table_tex0_{wood}"}})
        print("installed", wood)


if __name__ == "__main__":
    main()
