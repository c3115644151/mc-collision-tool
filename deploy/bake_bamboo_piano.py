#!/usr/bin/env python3
"""Bake the bamboo piano from the oak painting with the vanilla bamboo plank ramp.

The bamboo delivery has not arrived, and the mod's recolour rule is the standard one: keep the
authored structure, take the colour from tools/deploy/palettes.json (sampled from the pinned client
jar). So the oak painting is recoloured through its wood mask, re-embedded in a copy of the oak
bbmodel, and installed through the same path every delivered species uses.
"""
import base64
import io
import json
import shutil
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/deploy"))
import recolor
import prepare_piano_models as ppm
import install_piano_species as ips

DELIVERIES = ROOT / "tools/deploy/model_sources/instruments/piano_species"
TB = ROOT / "src/main/resources/assets/pastoral_home/textures/block"
BUILD = ROOT / "build/bamboo_piano"
WOOD = "bamboo"


def recoloured_delivery() -> Path:
    source = json.loads((DELIVERIES / "橡木钢琴.bbmodel").read_text(encoding="utf-8"))
    mask = Image.open(TB / "piano_recolor_mask.png").convert("RGBA")
    atlas = Image.open(io.BytesIO(base64.b64decode(
        source["textures"][0]["source"].split(",", 1)[1]))).convert("RGBA")
    pixels = recolor.slot_pixels(mask)
    target = recolor.ramp(WOOD, "wood", recolor.load_palettes())
    variant, evidence = recolor.variant(atlas, target, pixels)
    if evidence["outside_diff"]:
        raise SystemExit(f"{evidence['outside_diff']} texels changed outside the wood mask")
    buffer = io.BytesIO()
    variant.save(buffer, format="PNG")
    source["textures"][0]["source"] = "data:image/png;base64," + base64.b64encode(
        buffer.getvalue()).decode("ascii")
    BUILD.mkdir(parents=True, exist_ok=True)
    path = BUILD / "bamboo_piano.bbmodel"
    path.write_text(json.dumps(source, ensure_ascii=False), encoding="utf-8")
    print(WOOD, "wood bands", evidence["bands"], "->", [f"#{r:02X}{g:02X}{b:02X}"
                                                       for r, g, b in evidence["mapped"]])
    return path


def main() -> None:
    delivery = recoloured_delivery()
    keep = {name: TB / name for name in ("piano_recolor.png", "piano_recolor_particle.png")}
    stash = {name: path.read_bytes() for name, path in keep.items()}
    ppm.SOURCE = delivery
    ppm.main()
    ips.rename_models(WOOD)
    ips.rename_blockstate(WOOD)
    ips.copy_atlas(WOOD)
    for name, path in keep.items():
        path.write_bytes(stash[name])
    # 中性切片是中间产物，留着会让不存在的 "piano" 方块重新可注册。
    for stale in [ROOT / "src/main/resources/assets/pastoral_home/blockstates/piano.json",
                  ROOT / "src/main/resources/assets/pastoral_home/models/block/piano_item.json"] + [
            ROOT / f"src/main/resources/assets/pastoral_home/models/block/piano_l{l}_c{c}.json"
            for l in (0, 1) for c in (0, 1, 2)] + [
            ROOT / f"src/main/resources/assets/pastoral_home/models/block/{stem}.json"
            for stem in ("piano_white_key_standalone", "piano_black_key_standalone",
                         "piano_soft_pedal_standalone", "piano_sustain_pedal_standalone")]:
        if stale.is_file():
            stale.unlink()
    print("installed", WOOD)


if __name__ == "__main__":
    main()
