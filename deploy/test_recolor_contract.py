#!/usr/bin/env python3
"""Assert the shipped recoloured pieces follow the recolor contract.

The contract, as implemented in recolor.recolor_by_profile:
    * the mask only says which texels belong to the slot; the painting says how many colour bands
      the slot has and where each one sits;
    * the variant keeps the painting's band count and its luminance ratios (the artist's shading),
      and takes its hue from one base colour -- never from another piece of art;
    * every texel outside the slot is byte-identical.

This gate rebuilds every variant from the shipped painting and compares it with the file on disk, so
a hand edit or a stale bake fails instead of shipping.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import recolor  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
TEXTURES = ROOT / "src/main/resources/assets/dwelling_craft/textures/block"
PIECES = (("sofa_single", "sofa_single"), ("sofa_pair", "sofa_pair"),
          ("sofa_connector", "sofa_connector"))
COLOURS = ("white", "orange", "magenta", "light_blue", "yellow", "lime", "pink", "gray",
           "light_gray", "cyan", "purple", "blue", "brown", "green", "red", "black")
TOLERANCE = 0.02

failures: list[str] = []


def fail(message: str) -> None:
    failures.append(message)


def fabric(pixel, image) -> list[tuple[int, int]]:
    return [(x, y) for y in range(image.height) for x in range(image.width)
            if pixel[x, y][3] and pixel[x, y][1] > pixel[x, y][0] + 40
            and pixel[x, y][1] > pixel[x, y][2] + 40]


def check(stem: str, colour: str, palettes: dict) -> None:
    painting = Image.open(TEXTURES / f"{stem}.png").convert("RGBA")
    variant_path = TEXTURES / f"{stem}_{colour}.png"
    if not variant_path.is_file():
        fail(f"{variant_path.name} is missing")
        return
    variant = Image.open(variant_path).convert("RGBA")
    pixel = painting.load()
    points = fabric(pixel, painting)
    if not points:
        fail(f"{stem}: the painting carries no fabric slot")
        return
    ramp = [recolor.hex_to_rgb(value) for value in palettes["dye"][colour]]
    expected, report = recolor.recolor_by_profile(painting, points, ramp[len(ramp) // 2],
                                                  material="fabric")
    if expected.tobytes() != variant.tobytes():
        fail(f"{variant_path.name}: not what the painting plus the {colour} base produces")
    kept, _shares, _middle = recolor.effective_bands(painting, points)
    if report["bands"] != len(kept):
        fail(f"{stem}: {report['bands']} bands recoloured, {len(kept)} carry real area")
    allowed = {colour for colour in report["mapped"]}
    introduced = {out_pixel2 for point in points for out_pixel2 in [variant.load()[point][:3]]} - allowed
    if introduced:
        fail(f"{variant_path.name}: {len(introduced)} colours outside the base ladder")
    out_pixel = variant.load()
    for point in points:
        keep = pixel[point]
        got = out_pixel[point]
        if keep[3] != got[3]:
            fail(f"{variant_path.name} {point}: alpha changed")
            break
    outside_before = [(x, y) for y in range(painting.height) for x in range(painting.width)
                      if (x, y) not in set(points) and pixel[x, y] != variant.load()[x, y]]
    if outside_before:
        fail(f"{variant_path.name}: {len(outside_before)} texels changed outside the slot")


def main() -> int:
    palettes = recolor.load_palettes()
    overrides = json.loads((ROOT / 'tools/deploy/recolor_overrides.json').read_text(encoding='utf-8'))
    artistic = {name for name, source in overrides['pieces']['sofa']['colours'].items() if source == 'artist'}

    hashes = overrides['pieces']['sofa'].get('sha256', {})
    for stem, _label in PIECES:
        for colour in artistic:
            path = TEXTURES / f'{stem}_{colour}.png'
            expected = hashes.get(stem, {}).get(colour)
            if not path.is_file():
                fail(f'{path.name} is missing for an artist colour')
            elif expected and hashlib.sha256(path.read_bytes()).hexdigest()[:16] != expected:
                fail(f'{path.name}: not the artist atlas that was recorded')
        if not (TEXTURES / f"{stem}.png").is_file():
            fail(f"{stem}.png is missing, so nothing is bounded")
            continue
        for colour in COLOURS:
            if colour in artistic:
                continue
            check(stem, colour, palettes)
    if failures:
        print("recolor contract violated:")
        for message in failures[:20]:
            print("  -", message)
        return 1
    print(f"recolor contract holds for {len(PIECES)} shapes x {len(COLOURS)} colours")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
