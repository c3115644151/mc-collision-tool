#!/usr/bin/env python3
"""Install the piano deliveries as they are: one model set and one atlas per wood.

No recolour runs here. Each delivery ships geometry, UVs and a finished 128 px painting, so the
pipeline imports it, slices the six cells, extracts the keys and copies the atlas verbatim. What
 arrives on disk is what the artist painted; the palette work can build on this later.
"""
import json, shutil, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/deploy"))
import prepare_piano_models as ppm
import recolor_pieces

DELIVERIES = ROOT / "tools/deploy/model_sources/instruments/piano_species"
NAMES = {
    "橡木钢琴": "oak", "云杉木钢琴": "spruce", "白桦木钢琴": "birch", "深色橡木钢琴": "dark_oak",
    "金合欢木钢琴": "acacia", "樱花木钢琴": "cherry", "丛林木钢琴": "jungle",
    "红木钢琴_1": "mangrove", "绯红木钢琴": "crimson", "诡异木钢琴": "warped",
    "苍白木钢琴": "pale_oak",
}
MODELS = ROOT / "src/main/resources/assets/pastoral_home/models/block"
ITEMS = ROOT / "src/main/resources/assets/pastoral_home/items"
BLOCKSTATES = ROOT / "src/main/resources/assets/pastoral_home/blockstates"
TB = ROOT / "src/main/resources/assets/pastoral_home/textures/block"
INSTALLING = False


def rename_models(wood: str):
    for layer in (0, 1):
        for column in (0, 1, 2):
            source = MODELS / f"piano_l{layer}_c{column}.json"
            if not source.is_file():
                continue
            target = MODELS / f"piano_{wood}_l{layer}_c{column}.json"
            data = json.loads(source.read_text(encoding="utf-8"))
            data["textures"] = {
                key: f"pastoral_home:block/piano_{wood}" if not str(value).endswith("_particle")
                else f"pastoral_home:block/piano_particle_{wood}"
                for key, value in data.get("textures", {}).items()}
            target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                              encoding="utf-8", newline="\n")
    for stem in ("piano_white_key_standalone", "piano_black_key_standalone",
                 "piano_soft_pedal_standalone", "piano_sustain_pedal_standalone"):
        source = MODELS / f"{stem}.json"
        if not source.is_file():
            continue
        data = json.loads(source.read_text(encoding="utf-8"))
        data["textures"] = {
            key: f"pastoral_home:block/piano_{wood}" if not str(value).endswith("_particle")
            else f"pastoral_home:block/piano_particle_{wood}"
            for key, value in data.get("textures", {}).items()}
        (MODELS / f"{stem}_{wood}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    item = MODELS / "piano_item.json"
    if item.is_file():
        data = json.loads(item.read_text(encoding="utf-8"))
        data["textures"] = {
            key: f"pastoral_home:block/piano_{wood}" if not str(value).endswith("_particle")
            else f"pastoral_home:block/piano_particle_{wood}"
            for key, value in data.get("textures", {}).items()}
        (MODELS / f"piano_{wood}_item.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def rename_blockstate(wood: str):
    source = BLOCKSTATES / "piano.json"
    text = source.read_text(encoding="utf-8").replace("pastoral_home:block/piano_",
                                                      f"pastoral_home:block/piano_{wood}_")
    (BLOCKSTATES / f"{wood}_piano.json").write_text(text, encoding="utf-8", newline="\n")


def copy_atlas(wood: str):
    shutil.copyfile(TB / "piano_recolor.png", TB / f"piano_{wood}.png")
    shutil.copyfile(TB / "piano_recolor_particle.png", TB / f"piano_particle_{wood}.png")


def main():
    global INSTALLING
    INSTALLING = True
    # 直接以脚本运行时，prepare 里 import 到的是另一个模块实例，两边的开关要一起置位，
    # 否则 install -> ppm.main -> install 会多跑一轮。
    twin = sys.modules.get("install_piano_species")
    if twin is not None and twin is not sys.modules.get("__main__"):
        twin.INSTALLING = True
    recolor_pieces.build_piece = lambda *args, **kwargs: ({}, [])
    installed = {}
    for path in sorted(DELIVERIES.glob("*.bbmodel")):
        wood = NAMES.get(path.stem)
        if wood is None:
            continue
        ppm.SOURCE = path
        ppm.main()  # 只跑单套导入，不触发再安装
        rename_models(wood)
        rename_blockstate(wood)
        copy_atlas(wood)
        installed[wood] = path.name
    INSTALLING = False
    # 中性文件只是切片的中间产物：保留它们会让一个不存在的 "piano" 方块重新可注册。
    neutral_stems = ["piano_white_key_standalone", "piano_black_key_standalone",
                     "piano_soft_pedal_standalone", "piano_sustain_pedal_standalone"]
    for stale in [BLOCKSTATES / "piano.json", MODELS / "piano_item.json"] + [
            MODELS / f"piano_l{layer}_c{column}.json" for layer in (0, 1) for column in (0, 1, 2)] + [
            MODELS / f"{stem}.json" for stem in neutral_stems]:
        if stale.is_file():
            stale.unlink()
    import dedupe_piano_item_models
    dedupe_piano_item_models.main()
    missing = set(recolor_pieces.WOODS) - set(installed) - {"bamboo"}
    print("installed", len(installed), "deliveries")
    print("no delivery for", sorted(missing) or "none", "(bamboo pending art)")


if __name__ == "__main__":
    main()