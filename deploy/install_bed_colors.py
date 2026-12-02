#!/usr/bin/env python3
"""Install the delivered beds: one colourway per wool colour, art as delivered.

Every delivery shares the same sixteen cubes as the bed already in the pack, so the geometry is
stored once (bed_base.json) and each colour is a texture swap plus its own blockstate, item
definition and atlas. Nothing is recoloured here: the artist painted all sixteen.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/deploy"))
ASSETS = ROOT / "src/main/resources/assets/pastoral_home"
MODELS = ASSETS / "models/block"
BLOCKSTATES = ASSETS / "blockstates"
ITEMS = ASSETS / "items"
TEXTURES = ASSETS / "textures/block"
INCOMING = ROOT / "build/art_incoming/beds"
IMPORT = ROOT / "build/beds_import"

COLOURS = {
    "白色": "white", "橙色": "orange", "品红": "magenta", "浅蓝": "light_blue",
    "黄色": "yellow", "浅绿": "lime", "粉红": "pink", "深灰": "gray",
    "浅灰": "light_gray", "青色": "cyan", "紫色": "purple", "深蓝": "blue",
    "棕色": "brown", "深绿": "green", "红色": "red", "黑色": "black",
}
BASE = MODELS / "bed_base.json"


def write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
                    newline="\n")


def import_one(wood: str) -> dict:
    source = INCOMING / f"{wood}羊毛.bbmodel"
    out_model = IMPORT / f"{wood}.json"
    subprocess.run([sys.executable, str(ROOT / "tools/deploy/import_java_block_bbmodel.py"),
                    str(source), "--model-out", str(out_model),
                    "--texture-out", str(TEXTURES / f"bed_{COLOURS[wood]}.png"),
                    "--texture-name", f"bed_{COLOURS[wood]}"], check=True,
                   stdout=subprocess.DEVNULL)
    particle = TEXTURES / f"bed_{COLOURS[wood]}_particle.png"
    built = TEXTURES / f"{COLOURS[wood]}_particle.png"
    if built.is_file():
        built.replace(particle)
    return json.loads(out_model.read_text(encoding="utf-8"))


def main() -> None:
    geometry = None
    for chinese, colour in COLOURS.items():
        model = import_one(chinese)
        if geometry is None:
            geometry = model
            write(BASE, {"parent": geometry.get("parent", "minecraft:block/block"),
                         "ambientocclusion": geometry.get("ambientocclusion", True),
                         "textures": {"bb_texture_0": f"pastoral_home:block/bed_{colour}",
                                      "particle": f"pastoral_home:block/bed_{colour}_particle"},
                         "display": geometry.get("display", {}),
                         "elements": geometry["elements"]})
        write(MODELS / f"bed_{colour}.json",
              {"parent": "pastoral_home:block/bed_base",
               "textures": {"bb_texture_0": f"pastoral_home:block/bed_{colour}",
                            "particle": f"pastoral_home:block/bed_{colour}_particle"}})
        state = json.loads((BLOCKSTATES / "bed.json").read_text(encoding="utf-8"))
        for part in state.get("multipart", []):
            apply = part.get("apply")
            for entry in (apply if isinstance(apply, list) else [apply]):
                if "model" in entry:
                    entry["model"] = entry["model"].replace("block/bed", f"block/bed_{colour}")
        write(BLOCKSTATES / f"{colour}_bed.json", state)
        definition = json.loads((ITEMS / "bed.json").read_text(encoding="utf-8"))
        text = json.dumps(definition, ensure_ascii=False, indent=2)
        text = text.replace("item_icons/bed/", f"item_icons/{colour}_bed/")
        text = text.replace("block/bed\"", f"block/bed_{colour}\"")
        write(ITEMS / f"{colour}_bed.json", json.loads(text))
        print("installed", colour)


if __name__ == "__main__":
    main()