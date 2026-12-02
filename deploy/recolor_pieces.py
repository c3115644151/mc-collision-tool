#!/usr/bin/env python3
"""Generate one piece's wood variants from one authored texture plus a mask.

Inputs are the artist's delivery (a .bbmodel whose textures carry the colour atlas and the mask) and
tools/deploy/palettes.json (vanilla wood ramps). Outputs are the variant textures, one model per
wood, and the blockstate's "wood" dimension. Everything written here is generated: re-running is
idempotent, and no variant may ever be hand-edited.

    python tools/deploy/recolor_pieces.py piano "C:/.../piano.bbmodel"
    python tools/deploy/recolor_pieces.py table "C:/.../table.bbmodel"

The shipped colour is SPRUCE, so the spruce variant is the artist's atlas untouched and every other
wood is derived from it.
"""
from __future__ import annotations

import argparse
import base64
import copy
import io
import json
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "src/main/resources/assets/pastoral_home"
TEXTURES = ASSETS / "textures/block"
MODELS = ASSETS / "models/block"
BLOCKSTATES = ASSETS / "blockstates"
BUILD = ROOT / "build/recolor"
SOURCES = ROOT / "tools/deploy/model_sources"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import recolor  # noqa: E402

WOODS = ("spruce", "oak", "birch", "dark_oak", "acacia", "cherry")
DEFAULT_WOOD = "spruce"

PIECES = {
    "piano": {
        "blockstate": "piano",
        "block": "{wood}_piano",
        "item_template": "piano_item",
        "atlas": "piano_recolor",
        "model_prefix": "piano_",
        "models": [f"piano_l{layer}_c{column}" for layer in (0, 1) for column in (0, 1, 2)],
    },
    "table": {
        "blockstate": "seamless_table",
        "block": "{wood}_seamless_table",
        "item_template": "table_item",
        "atlas": "table_tex0",
        "model_prefix": "table_",
        "models": None,  # read from the blockstate
    },
}


def decode_textures(bbmodel: Path) -> list[Image.Image]:
    data = json.loads(bbmodel.read_text(encoding="utf-8"))
    return [Image.open(io.BytesIO(base64.b64decode(entry["source"].split(",", 1)[1]))).convert("RGBA")
            for entry in data["textures"]]


def blockstate_models(name: str) -> list[str]:
    path = BLOCKSTATES / f"{name}.json"
    if not path.is_file():
        path = SOURCES / "blockstates" / f"{name}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    found = set()
    for part in data.get("multipart", []):
        apply = part.get("apply", {})
        for entry in (apply if isinstance(apply, list) else [apply]):
            if "model" in entry:
                found.add(entry["model"].split("/")[-1])
    return sorted(found)


def base_stem(prefix: str, woods: tuple[str, ...], stem: str) -> str:
    """The wood-neutral model or texture stem. Re-runs accept their own output."""
    for wood in woods:
        head = f"{prefix}{wood}_"
        if stem.startswith(head):
            return f"{prefix}{stem[len(head):]}"
    if not stem.startswith(prefix):
        raise SystemExit(f"{stem} does not start with {prefix}")
    return stem


def classify(path: str, atlas: str, woods: tuple[str, ...]) -> tuple[str | None, str]:
    """What a texture reference points at: the colour atlas, a particle, or neither."""
    stem = path[len("block/"):] if path.startswith("block/") else path.split("/")[-1]
    if stem == atlas or (stem.startswith(f"{atlas}_") and stem[len(atlas) + 1:] in woods):
        return "atlas", atlas
    if "_particle" in stem:
        return "particle", stem.rsplit("_particle", 1)[0]
    return None, stem


def variant_models(source: Path, target: Path, atlas: str, wood: str, woods: tuple[str, ...]) -> None:
    data = json.loads(source.read_text(encoding="utf-8"))
    out = copy.deepcopy(data)
    for key, value in out.get("textures", {}).items():
        kind, stem = classify(value.split(":")[-1], atlas, woods)
        if kind == "atlas":
            out["textures"][key] = f"pastoral_home:block/{atlas}_{wood}"
        elif kind == "particle":
            if not (TEXTURES / f"{stem}_particle.png").is_file():
                raise SystemExit(f"{source.name}: missing particle {stem}_particle.png")
            out["textures"][key] = f"pastoral_home:block/{stem}_particle_{wood}"
    if data.get("elements") != out.get("elements"):
        raise SystemExit(f"{source.name}: variant changed geometry")
    if out.get("textures") == data.get("textures"):
        raise SystemExit(f"{source.name}: nothing referenced the atlas {atlas}")
    target.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def strip_wood(entry: dict, prefix: str, woods: tuple[str, ...]) -> dict:
    """One blockstate part reduced to its wood-neutral form."""
    clone = copy.deepcopy(entry)
    clone.get("when", {}).pop("wood", None)
    if "when" in clone and not clone["when"]:
        # An empty condition object is not "always matches" to the multipart loader: the variant
        # then has no part at all and the block bakes minecraft:missing (the purple cube in game).
        # The always-on part has to lose its "when" key instead.
        del clone["when"]
    apply = clone["apply"]
    for item in (apply if isinstance(apply, list) else [apply]):
        item["model"] = "pastoral_home:block/" + base_stem(prefix, woods, item["model"].split("/")[-1])
    return clone


def write_wood_blockstates(piece: dict, woods: tuple[str, ...]) -> list[Path]:
    """Write one blockstate per wood, because the wood is the block id.

    The neutral blockstate is a staging file: the piece importer still writes it (facing, layer,
    column and the connection flags all live there); this split turns it into <wood>_<piece>.json
    files whose parts reference that wood models, then removes the staging file so nothing can
    register a block under the old neutral id again.
    """
    name, prefix = piece["blockstate"], piece["model_prefix"]
    # The piano importer regenerates its neutral blockstate every run; the table's was authored once,
    # so its neutral form is committed next to the model sources and the staging copy is only the
    # importer's scratch file.
    source = SOURCES / "blockstates" / (name + ".json")
    if not source.is_file():
        source = BLOCKSTATES / (name + ".json")
    data = json.loads(source.read_text(encoding="utf-8"))
    if "multipart" not in data:
        raise SystemExit(source.name + ": only multipart blockstates are split per wood")
    neutral, seen = [], set()
    for part in data["multipart"]:
        clone = strip_wood(part, prefix, woods)
        key = json.dumps(clone, sort_keys=True)
        if key not in seen:
            seen.add(key)
            neutral.append(clone)
    written = []
    for wood in woods:
        parts = []
        for part in neutral:
            clone = copy.deepcopy(part)
            apply = clone["apply"]
            for entry in (apply if isinstance(apply, list) else [apply]):
                stem = base_stem(prefix, woods, entry["model"].split("/")[-1])
                entry["model"] = "pastoral_home:block/" + prefix + wood + "_" + stem[len(prefix):]
            parts.append(clone)
        path = BLOCKSTATES / (piece["block"].format(wood=wood) + ".json")
        path.write_text(json.dumps({"multipart": parts}, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8", newline="\n")
        written.append(path)
    staging = BLOCKSTATES / (name + ".json")
    if staging.is_file():
        staging.unlink()
    return written


def write_wood_items(piece: dict, woods: tuple[str, ...]) -> list[Path]:
    """One item model and one item definition per wood.

    The wood is the item id, so a stack knows what it will place without carrying a component, and
    the creative tab lists six entries instead of one that silently places spruce.
    """
    prefix, atlas = piece["model_prefix"], piece["atlas"]
    # The neutral item model is a build input, not a shipped asset: one woodless copy lives under
    # model_sources and every shipped <wood>_item.json is derived from it.
    template = SOURCES / "models" / (piece["item_template"] + ".json")
    if not template.is_file():
        raise SystemExit(template.name + " is missing; run the piece importer first")
    data = json.loads(template.read_text(encoding="utf-8"))
    written = []
    for wood in woods:
        out = copy.deepcopy(data)
        swapped = 0
        for key, value in out.get("textures", {}).items():
            kind, stem = classify(value.split(":")[-1], atlas, woods)
            if kind == "atlas":
                out["textures"][key] = "pastoral_home:block/" + atlas + "_" + wood
                swapped += 1
            elif kind == "particle":
                # The item's own break particle is not part of a piece's recolour set; keep the
                # neutral one rather than point at a file no generator writes.
                candidate = TEXTURES / (stem + "_particle_" + wood + ".png")
                if candidate.is_file():
                    out["textures"][key] = "pastoral_home:block/" + stem + "_particle_" + wood
                    swapped += 1
        if not swapped:
            raise SystemExit(template.name + ": nothing referenced the atlas " + atlas)
        model_name = prefix + wood + "_item"
        path = MODELS / (model_name + ".json")
        path.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8", newline="\n")
        written.append(path)
        item_id = piece["block"].format(wood=wood)
        item_path = ASSETS / ("items/" + item_id + ".json")
        item_path.parent.mkdir(parents=True, exist_ok=True)
        item_path.write_text(json.dumps({"model": {"type": "minecraft:model",
                                                   "model": "pastoral_home:block/" + model_name}},
                                         ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8", newline="\n")
        written.append(item_path)
    stale = ASSETS / ("items/" + piece["blockstate"] + ".json")
    if stale.is_file():
        stale.unlink()
    return written

STANDALONE_STEMS = ("piano_white_key_standalone", "piano_black_key_standalone",
                    "piano_soft_pedal_standalone", "piano_sustain_pedal_standalone")


def clone_key_models(woods: tuple[str, ...]) -> list[Path]:
    """每木种一份键/踏板网格：几何与 UV 照抄母版，只换图集引用。"""
    written = []
    for stem in STANDALONE_STEMS:
        source = MODELS / f"{stem}.json"
        if not source.is_file():
            continue
        neutral = json.loads(source.read_text(encoding="utf-8"))
        for wood in woods:
            clone = json.loads(json.dumps(neutral))
            textures = clone.get("textures", {})
            for key, value in list(textures.items()):
                name = str(value)
                if name.endswith("_particle"):
                    name = name[: -len("_particle")] + f"_particle_{wood}"
                else:
                    name = f"{name}_{wood}"
                textures[key] = name
            path = MODELS / f"{stem}_{wood}.json"
            path.write_text(json.dumps(clone, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8", newline="\n")
            written.append(path)
    return written


def build_piece(name: str, bbmodel: Path | None = None, woods: tuple[str, ...] = WOODS):
    """Rebuild one piece's variants from its delivery. The only place that owns recolouring."""
    piece = PIECES[name]

    atlas = piece["atlas"]
    prefix = piece["model_prefix"]
    palettes = recolor.load_palettes()
    # 基色与遮罩的唯一来源是磁盘上的那两个文件，导入器负责把它们从交付里折出来；这里只负责
    # 变体。这里曾经从 bbmodel 的"第一张贴图"重写基色——而模型的面其实采样第二张，于是每跑一次
    # 就把带琴键的那张挤掉，游戏里琴键整块消失，且没有任何地方报错。
    atlas_path = TEXTURES / f"{atlas}.png"
    mask_path = TEXTURES / f"{atlas}_mask.png"
    if not atlas_path.is_file():
        raise SystemExit(f"{atlas_path.name} does not exist; run the piece importer first")
    colour = Image.open(atlas_path).convert("RGBA")
    if mask_path.is_file():
        mask = Image.open(mask_path).convert("RGBA")
    else:
        if bbmodel is None:
            raise SystemExit(f"{mask_path.name} does not exist")
        embedded = next((image for image in decode_textures(bbmodel)
                         if recolor.slot_pixels(image)), None)
        if embedded is None:
            raise SystemExit(f"{bbmodel.name} carries no mask and {mask_path.name} does not exist")
        mask = embedded
    if mask.size != colour.size:
        raise SystemExit(f"mask {mask.size} != atlas {colour.size}")

    pixels = recolor.slot_pixels(mask)
    if not pixels:
        raise SystemExit("mask carries no slot pixels")
    painted = recolor.source_ramp(colour, pixels)
    mask, filled = recolor.complete_mask(mask, colour, painted)
    mask.save(TEXTURES / f"{atlas}_mask.png")
    written = [TEXTURES / f"{atlas}_mask.png"]
    pixels = recolor.slot_pixels(mask)

    raw = piece["models"] or blockstate_models(piece["blockstate"])
    models = sorted({base_stem(prefix, woods, model) for model in raw})
    report = {"piece": name, "atlas": atlas, "atlas_from": "disk", "slot_pixels": len(pixels),
              "bands": len(painted), "mask_completed": len(filled),
              "mask_completed_sample": [list(point) for point in filled[:5]],
              "models": models, "variants": {}}
    for wood in woods:
        target = recolor.ramp(wood, "wood", palettes)
        variant_atlas, evidence = recolor.variant(colour, target, pixels)
        if evidence["outside_diff"]:
            raise SystemExit(f"{name}/{wood}: {evidence['outside_diff']} texels changed outside "
                             f"the mask")
        lut, _ = recolor.build_lut(colour, pixels, target)
        variant_atlas.save(TEXTURES / f"{atlas}_{wood}.png")
        written.append(TEXTURES / f"{atlas}_{wood}.png")
        for model in models:
            data = json.loads((MODELS / f"{model}.json").read_text(encoding="utf-8"))
            for value in set(data.get("textures", {}).values()):
                kind, stem = classify(value.split(":")[-1], atlas, woods)
                if kind != "particle":
                    continue
                base_particle = TEXTURES / f"{stem}_particle.png"
                if not base_particle.is_file():
                    raise SystemExit(f"{model}: missing particle {base_particle.name}")
                image = Image.open(base_particle).convert("RGBA")
                recolor.recolor(image, lut).save(TEXTURES / f"{stem}_particle_{wood}.png")
                written.append(TEXTURES / f"{stem}_particle_{wood}.png")
        for model in models:
            variant_path = MODELS / f"{prefix}{wood}_{model[len(prefix):]}.json"
            variant_models(MODELS / f"{model}.json", variant_path, atlas, wood, woods)
            written.append(variant_path)
        report["variants"][wood] = {
            "models": len(models),
            "bands": evidence["bands"],
            "outside_diff": evidence["outside_diff"],
            "painted": [f"#{r:02X}{g:02X}{b:02X}" for r, g, b in (tuple(c) for c in evidence["painted"])],
            "palette": [f"#{r:02X}{g:02X}{b:02X}" for r, g, b in (tuple(c) for c in evidence["mapped"])],
        }

    # 颜色只有一条路：recolor.variant 把交付画稿的色档按序号换成 palettes.json 的原版色带。
    # 钢琴的 11 个木种画稿已经由 install_piano_species 原样装好，这里只补竹。
    if name == "piano":
        written += clone_key_models(woods)
    blockstates = write_wood_blockstates(piece, woods)
    written += blockstates
    written += write_wood_items(piece, woods)
    report["blockstates"] = [path.name for path in blockstates]
    BUILD.mkdir(parents=True, exist_ok=True)
    (BUILD / f"{name}_recolor.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return report, written


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("piece", choices=sorted(PIECES))
    parser.add_argument("bbmodel", type=Path, nargs="?")
    parser.add_argument("--woods", default=",".join(WOODS))
    args = parser.parse_args()
    report, _ = build_piece(args.piece, args.bbmodel, tuple(args.woods.split(",")))
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()