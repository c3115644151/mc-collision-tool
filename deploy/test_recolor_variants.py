#!/usr/bin/env python3
"""Assert the shipped colour variants are exactly what the contract says they are.

The gate does not trust the generator's own report: it rebuilds every variant from the shipped
atlas, mask and palette, and compares the result with the file on disk. That one comparison covers
the two rules a human cannot eyeball at 128 px:
    * outside the mask the variant is byte-identical to the artist's atlas;
    * inside it, band i is band i of the reference ramp -- colour comes from the palette, never
      from whichever colourway was painted (a hue-shift keeps the painting's lightness and gives
      every species the same level).
Then it checks the structure the game actually reads: every variant model is a texture swap of its
base model, and the blockstate offers a variant for every wood.

Reads src/main/resources and tools/deploy/palettes.json; needs no build.
"""
from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mcmodel"))
import recolor  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "src/main/resources/assets/pastoral_home"
TEXTURES = ASSETS / "textures/block"
MODELS = ASSETS / "models/block"
BLOCKSTATES = ASSETS / "blockstates"

WOODS = ("spruce", "oak", "birch", "dark_oak", "acacia", "cherry")
DEFAULT_WOOD = "spruce"
PIECES = {
    "piano": {"atlas": "piano_recolor", "prefix": "piano_", "blockstate": "piano",
              "block": "{wood}_piano"},
    "table": {"atlas": "table_tex0", "prefix": "table_", "blockstate": "seamless_table",
              "block": "{wood}_seamless_table"},
}

failures: list[str] = []


def fail(message: str) -> None:
    failures.append(message)


def check_palette_pin(palettes: dict) -> None:
    source = palettes.get("source", {})
    if not source.get("sha256_12"):
        fail("palettes.json carries no source.sha256_12: the ramps are not pinned to a client jar")
    absent = set(WOODS) - set(palettes.get("wood", {}))
    if absent:
        fail(f"palettes.json has no ramp for {sorted(absent)}")


def check_atlases(piece: str, atlas: str, palettes: dict) -> float:
    base = Image.open(TEXTURES / f"{atlas}.png").convert("RGBA")
    mask_path = TEXTURES / f"{atlas}_mask.png"
    if not mask_path.is_file():
        fail(f"{piece}: {mask_path.name} is missing, so nothing bounds the recolour")
        return 0.0
    mask = Image.open(mask_path).convert("RGBA")
    if mask.size != base.size:
        fail(f"{piece}: mask {mask.size} != atlas {base.size}")
        return 0.0
    pixels = recolor.slot_pixels(mask)
    if not pixels:
        fail(f"{piece}: the mask marks no slot pixel")
        return 0.0
    painted = recolor.source_ramp(base, pixels)
    holes = recolor.uncovered(base, pixels, painted)
    if holes:
        fail(f"{piece}: {len(holes)} slot texels sit outside the mask (e.g. {holes[:3]}); "
             f"regenerate so complete_mask fills them")

    worst = 0
    for wood in WOODS:
        target = recolor.ramp(wood, "wood", palettes)
        shipped_path = TEXTURES / f"{atlas}_{wood}.png"
        if not shipped_path.is_file():
            fail(f"{piece}/{wood}: {shipped_path.name} does not exist")
            continue
        shipped = Image.open(shipped_path).convert("RGBA")
        if shipped.size != base.size:
            fail(f"{piece}/{wood}: {shipped.size} != {base.size}")
            continue
        expected, _ = recolor.variant(base, target, pixels)
        if shipped.tobytes() != expected.tobytes():
            fail(f"{piece}/{wood}: {shipped_path.name} differs from a fresh build of the contract")
        # index in, colour out: band i of the shipped file has to be band i of the reference ramp,
        # with nothing in between. A tolerance here would let a hue-shift filter back in.
        bands = recolor.source_ramp(shipped, pixels)
        reference = recolor.resample(target, len(bands))
        if len(bands) != len(painted):
            fail(f"{piece}/{wood}: {len(bands)} bands, the painting has {len(painted)}")
        for painted_band, band, want in zip(painted, bands, reference):
            worst = max(worst, max(abs(a - b) for a, b in zip(band, want)))
            if band != want:
                fail(f"{piece}/{wood}: band {painted_band} shipped as #{band[0]:02X}{band[1]:02X}{band[2]:02X}, "
                     f"the palette says #{want[0]:02X}{want[1]:02X}{want[2]:02X}")
        source_px, shipped_px = base.load(), shipped.load()
        outside = sum(1 for y in range(base.height) for x in range(base.width)
                      if (x, y) not in pixels and source_px[x, y] != shipped_px[x, y])
        if outside:
            fail(f"{piece}/{wood}: {outside} texels changed outside the mask")
    return worst


STANDALONE = ("piano_white_key_standalone", "piano_black_key_standalone",
              "piano_soft_pedal_standalone", "piano_sustain_pedal_standalone")


def check_sample_coverage(piece: str, atlas: str) -> int:
    """Every texel a render-only mesh samples has to be painted, or it draws nothing at all.

    The keyboard and the pedals are not part of the block state: a block entity renderer draws them
    from standalone models whose UVs point at the same atlas. Importing only one of the delivery's
    two sheets leaves those islands empty, and the furniture renders without a keyboard while every
    other gate stays green. This is the assertion that catches that.
    """
    image = Image.open(TEXTURES / f"{atlas}.png").convert("RGBA")
    checked = 0
    for name in STANDALONE:
        path = MODELS / f"{name}.json"
        if not path.is_file():
            continue
        model = json.loads(path.read_text(encoding="utf-8"))
        blank = []
        for element in model["elements"]:
            for spec in element["faces"].values():
                x0, y0, x1, y1 = spec["uv"]
                left = int(round(min(x0, x1) / 16 * image.width))
                top = int(round(min(y0, y1) / 16 * image.height))
                right = int(round(max(x0, x1) / 16 * image.width))
                bottom = int(round(max(y0, y1) / 16 * image.height))
                for y in range(top, max(top + 1, bottom)):
                    for x in range(left, max(left + 1, right)):
                        if image.getpixel((x, y))[3] == 0:
                            blank.append((x, y))
        checked += 1
        if blank:
            fail(f"{piece}: {name} samples {len(blank)} transparent texels of {atlas}.png "
                 f"(e.g. {blank[:3]}); the atlas is not the sheet this mesh paints")
    return checked


def neutral(prefix: str, stem: str) -> str:
    for wood in WOODS:
        if stem.startswith(f"{prefix}{wood}_"):
            return f"{prefix}{stem[len(prefix) + len(wood) + 1:]}"
    return stem


def check_models(piece: str, prefix: str, atlas: str, blockstate: str, block: str) -> int:
    neutral_path = BLOCKSTATES / f"{blockstate}.json"
    if neutral_path.is_file():
        fail(f"{piece}: {neutral_path.name} still exists; the wood is the block id now, so a neutral "
             f"blockstate registers a block no one can place")
    # One blockstate per wood, and each one may only reference its own wood's models: a stray
    # spruce model inside oak_piano would paint two woods in one cabinet.
    entries, referenced = [], set()
    for wood in WOODS:
        path = BLOCKSTATES / (block.format(wood=wood) + ".json")
        if not path.is_file():
            fail(f"{piece}/{wood}: {path.name} does not exist")
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        parts = data.get("multipart") or []
        variants = data.get("variants") or {}
        entries = [entry for part in parts
                   for entry in (part["apply"] if isinstance(part["apply"], list) else [part["apply"]])]
        wood_keys = [part["when"]["wood"] for part in parts if "wood" in part.get("when", {})]
        if wood_keys:
            fail(f"{piece}/{wood}: {path.name} still keys parts on a wood property")
        own = {entry["model"].split("/")[-1] for entry in entries}
        own |= {variant["model"].split("/")[-1] for apply in variants.values()
                for variant in (apply if isinstance(apply, list) else [apply])}
        foreign = sorted(model for model in own
                         if not model.startswith(f"{prefix}{wood}_"))
        if foreign:
            fail(f"{piece}/{wood}: {path.name} references {foreign}, which belong to another wood")
        # An empty "when" is not "always": the multipart loader matches nothing, the state has no
        # part, and the block bakes minecraft:missing -- the purple cube players see in game.
        empty = [index for index, part in enumerate(parts) if "when" in part and not part["when"]]
        if empty:
            fail(f"{piece}/{wood}: {path.name} parts {empty} carry an empty when")
        flags = sorted({key for part in parts for key in part.get("when", {})
                        if isinstance(part.get("when", {}).get(key), bool)})
        # Only boolean axes are enumerated here: an enum axis such as facing multiplies the parts
        # and a piece may legitimately leave unreachable values (the piano's third layer) unwritten.
        for combo in itertools.product([False, True], repeat=len(flags)) if flags else []:
            probe = dict(zip(flags, combo))
            covered = any("when" not in part
                          or all(probe.get(key) == value for key, value in part["when"].items())
                          for part in parts)
            if not covered:
                fail(f"{piece}/{wood}: {path.name} leaves {probe} with no model")
        referenced |= own
    checked = 0
    for stem in sorted(referenced):
        model_path = MODELS / f"{stem}.json"
        if not model_path.is_file():
            fail(f"{piece}: blockstate references {stem}, which does not exist")
            continue
        model = json.loads(model_path.read_text(encoding="utf-8"))
        wood = next((value for value in WOODS if stem.startswith(f"{prefix}{value}_")), None)
        if wood is None:
            fail(f"{piece}: {stem} carries no wood token")
            continue
        base_path = MODELS / f"{neutral(prefix, stem)}.json"
        if not base_path.is_file():
            fail(f"{piece}: {stem} has no base model {base_path.name}")
            continue
        base = json.loads(base_path.read_text(encoding="utf-8"))
        if model.get("elements") != base.get("elements"):
            fail(f"{piece}/{stem}: geometry differs from {base_path.name}")
        textures = " ".join(model.get("textures", {}).values())
        if f"block/{atlas}_{wood}" not in textures:
            fail(f"{piece}/{stem}: does not reference block/{atlas}_{wood}")
        if stem in {neutral(prefix, other) for other in referenced}:
            fail(f"{piece}/{stem}: the blockstate points at a base model that has no wood")
        checked += 1
    return checked


def main() -> int:
    palettes = recolor.load_palettes()
    check_palette_pin(palettes)
    worst = 0.0
    models = 0
    for piece, spec in PIECES.items():
        worst = max(worst, check_atlases(piece, spec["atlas"], palettes))
        models += check_models(piece, spec["prefix"], spec["atlas"], spec["blockstate"], spec["block"])
        if piece == "piano":
            check_sample_coverage(piece, spec["atlas"])
    if failures:
        print("gate-recolor FAILED")
        for message in failures:
            print(f"  - {message}")
        return 1
    print(f"gate-recolor OK: {len(PIECES)} pieces, {len(WOODS)} woods, {models} models, "
          f"{len(WOODS) * len(PIECES)} atlases, max band deviation from palette {worst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
