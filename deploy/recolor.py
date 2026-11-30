#!/usr/bin/env python3
"""Turn one authored texture plus a mask into a family of colour variants.

The artist paints one colourway and a mask; this module owns every value that varies. Nothing here
picks a colour: the reference ramps come from tools/deploy/palettes.json, which is sampled from the
pinned client jar, so a recoloured piece reads as the vanilla wood or dye it claims to be.

Contract (design/model-recolor-contract.md):
    * the mask is the same size as the texture; a pixel is "in the slot" when the mask is opaque and
      carries the slot colour;
    * the slot's distinct colours are the ramp, ordered by luminance; inside the slot the painting is
      flat band art, so every opaque texel is exactly one of them (no anti-aliased blend to interpolate);
    * **index in, colour out**: band i becomes the corresponding band of the reference ramp. The
      artifact carries structure, the palette carries colour -- so the level of a species (cherry
      light, dark oak dark) comes from the reference, not from whichever colourway was painted.
      Carrying the painting's luminance over instead is a hue-shift filter, not a recolour: it gives
      every species the same lightness and turns vanilla cherry into plum;
    * the mask may be incomplete: texels that carry one of the slot's own colours but were left
      unpainted are reported by `uncovered` and completed by `complete_mask` from the atlas
      itself (colour-exact, counted in the build report) -- never by painting them silently at
      recolor time;
    * every texel outside the slot is byte-identical in every variant, and the gate asserts it.
"""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
PALETTES = ROOT / "tools/deploy/palettes.json"
WOOD_SLOT = (255, 0, 0)
FABRIC_SLOT = (0, 255, 0)


def lum(rgb) -> float:
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]


def load_palettes(path: Path = PALETTES) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    return tuple(int(value[index:index + 2], 16) for index in (1, 3, 5))


def ramp(name: str, kind: str, palettes: dict) -> list[tuple[int, int, int]]:
    table = palettes[kind]
    if name not in table:
        raise SystemExit(f"palette {kind}.{name} is not in {PALETTES.name}")
    return [hex_to_rgb(value) for value in table[name]]


def slot_pixels(mask: Image.Image, slot=WOOD_SLOT) -> set[tuple[int, int]]:
    px = mask.convert("RGBA").load()
    return {(x, y) for y in range(mask.height) for x in range(mask.width)
            if px[x, y][3] > 0 and px[x, y][:3] == slot}


def source_ramp(image: Image.Image, pixels: set[tuple[int, int]]) -> list[tuple[int, int, int]]:
    """The slot's painted bands, darkest first. Off-band blends are not part of the ramp."""
    px = image.load()
    colours = {px[x, y][:3] for x, y in pixels if px[x, y][3] > 0}
    if not colours:
        raise SystemExit("the mask marks a region the texture does not paint")
    return sorted(colours, key=lum)


def resample(target: list[tuple[int, int, int]], count: int) -> list[tuple[int, int, int]]:
    """Fit the reference ramp to the band count the artist drew, interpolating in RGB.

    A reference with more bands than the painting has (or fewer) is normal: the band count is the
    art's, the colours are the palette's. Interpolating between neighbouring reference bands keeps
    the ramp monotonic, so index i still means "the i-th tone of this species".
    """
    if count == len(target):
        return list(target)
    if count == 1:
        return [target[len(target) // 2]]
    out = []
    for index in range(count):
        position = index / (count - 1) * (len(target) - 1)
        low = int(position)
        high = min(low + 1, len(target) - 1)
        blend = position - low
        out.append(tuple(round(target[low][i] * (1 - blend) + target[high][i] * blend) for i in range(3)))
    return out


def uncovered(image: Image.Image, pixels: set[tuple[int, int]],
              painted: list[tuple[int, int, int]]) -> list[tuple[int, int]]:
    """Slot-coloured texels the mask does not mark. A complete mask returns an empty list."""
    px = image.load()
    palette = set(painted)
    return [(x, y) for y in range(image.height) for x in range(image.width)
            if (x, y) not in pixels and px[x, y][3] > 0 and px[x, y][:3] in palette]


def complete_mask(mask: Image.Image, image: Image.Image, painted: list[tuple[int, int, int]],
                  slot=WOOD_SLOT):
    """Paint the slot colour over slot-coloured texels the mask misses.

    Called before the build so the mask on disk and in the delivery agree with the atlas; the count
    goes into the report, which is how "the artist's mask had holes" stays visible instead of
    disappearing into a silent fill during recolouring.
    """
    out = mask.copy()
    px, src = out.load(), image.load()
    filled = []
    for x, y in uncovered(image, slot_pixels(out, slot), painted):
        if src[x, y][3] > 0:
            px[x, y] = (*slot, 255)
            filled.append((x, y))
    return out, filled


def build_lut(image: Image.Image, pixels: set[tuple[int, int]],
              target: list[tuple[int, int, int]]) -> tuple[dict, list[tuple[int, int, int]]]:
    painted = source_ramp(image, pixels)
    references = resample(target, len(painted))
    return dict(zip(painted, references)), painted


def recolor(image: Image.Image, lut: dict) -> Image.Image:
    out = image.convert("RGBA").copy()
    px = out.load()
    for y in range(out.height):
        for x in range(out.width):
            r, g, b, a = px[x, y]
            if a and (r, g, b) in lut:
                nr, ng, nb = lut[(r, g, b)]
                px[x, y] = (nr, ng, nb, a)
    return out


def variant(image: Image.Image, target: list[tuple[int, int, int]], pixels: set[tuple[int, int]]):
    """Recolour one texture; also return the evidence the gates assert on."""
    lut, painted = build_lut(image, pixels, target)
    holes = uncovered(image, pixels, painted)
    if holes:
        raise SystemExit(f"the mask misses {len(holes)} slot texels, e.g. {holes[:5]}; run complete_mask first")
    stray = sorted(colour for (x, y), colour in (((x, y), image.load()[x, y][:3]) for (x, y) in pixels
                                                 if image.load()[x, y][3] > 0) if colour not in lut)
    if stray:
        raise SystemExit(f"inside the mask {len(set(stray))} colours are not flat bands, e.g. "
                         f"{stray[:3]}; a recolour cannot interpolate a blend, repaint the band flat")
    result = recolor(image, lut)
    a, b = image.load(), result.load()
    leaked = sum(1 for y in range(image.height) for x in range(image.width)
                 if (x, y) not in pixels and a[x, y] != b[x, y])
    return result, {
        "painted": [list(colour) for colour in painted],
        "mapped": [list(value) for value in lut.values()],
        "bands": len(painted),
        "outside_diff": leaked,
    }
