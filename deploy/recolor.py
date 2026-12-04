#!/usr/bin/env python3
"""Turn one authored texture plus a mask into a family of colour variants.

The artist paints one colourway and a mask; this module owns every value that varies. Nothing here
picks a colour: the reference ramps come from <project>/artwork/index/recolor/palettes.json, sampled from the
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

import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))


import json
from pathlib import Path

from PIL import Image

from engine.project import palette_shading, palettes  # noqa: E402

PALETTES = palettes()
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

def slot_bands(image: Image.Image, pixels) -> tuple[list[tuple[int, int, int]], dict]:
    """Distinct colours of one slot, ordered dark to light, with how many texels each covers."""
    counts: dict[tuple[int, int, int], int] = {}
    load = image.load()
    for point in pixels:
        colour = load[point][:3]
        counts[colour] = counts.get(colour, 0) + 1
    bands = sorted(counts, key=lum)
    return bands, counts


def luminance_profile(bands: list[tuple[int, int, int]]) -> list[float]:
    """Each band's luminance relative to the middle band: the painting's shading relationships."""
    reference = max(1.0, lum(bands[len(bands) // 2]))
    return [lum(band) / reference for band in bands]


def ramp_from_base(base: tuple[int, int, int], ratios: list[float],
                   clamp: tuple[float, float] = (0.65, 1.30)) -> list[tuple[int, int, int]]:
    """A target ramp that keeps the painting's relative shading around one base colour.

    The vanilla wood/dye ramps carry four bands inside a narrow luminance spread (measured 15-33
    against this painting's 66.8), so replacing band i with ramp band i compresses the painting's
    folds into a flat colour. Here the ramp is rebuilt from the painting's own ratios instead; the
    clamp only stops the extremes from going fluorescent or muddy.
    """
    out = []
    for ratio in ratios:
        scale = min(clamp[1], max(clamp[0], ratio))
        out.append(tuple(max(0, min(255, int(round(channel * scale)))) for channel in base))
    return out


def recolor_by_profile(image: Image.Image, pixels, base: tuple[int, int, int],
                       clamp: tuple[float, float] = (0.65, 1.30), knobs: dict | None = None,
                       material: str | None = None):
    """Recolour one slot: same band count, same relative shading, colours from the base only.

    Only bands that carry real area take part (see effective_bands); the mid tone is the
    area-weighted middle band, so a painting that is mostly light shades does not come out dark."""
    kept, shares, middle = effective_bands(image, pixels)
    bands = kept
    counts = shares
    ratios = [lum(band) / max(1.0, lum(middle)) for band in bands]
    if knobs is None and material:
        knobs = shading_for(base, material)
    targets = ramp_from_profile(base, ratios, knobs=knobs)
    kept_lut = dict(zip(bands, targets))
    lut = {band: kept_lut[band] if band in kept_lut else
           kept_lut[min(bands, key=lambda candidate: abs(lum(candidate) - lum(band)))]
           for band in slot_bands(image, pixels)[0]}
    out = image.copy()
    load = out.load()
    for point in pixels:
        r, g, b, a = load[point]
        nr, ng, nb = lut[(r, g, b)]
        load[point] = (nr, ng, nb, a)
    return out, {"bands": len(bands), "pixels": len(pixels), "counts": counts,
                 "ratios": ratios, "mapped": targets}

def _srgb_to_lab(colour: tuple[int, int, int]) -> tuple[float, float, float]:
    def linear(channel: float) -> float:
        channel /= 255.0
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(value) for value in colour)
    x = 0.4124 * r + 0.3576 * g + 0.1805 * b
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = 0.0193 * r + 0.1192 * g + 0.9505 * b
    def f(value: float) -> float:
        return value ** (1 / 3) if value > 0.008856 else 7.787 * value + 16 / 116
    fx, fy, fz = f(x / 0.95047), f(y), f(z / 1.08883)
    return (116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz))


def _lab_to_srgb(lab: tuple[float, float, float]) -> tuple[int, int, int]:
    lightness, a, b = lab
    fy = (lightness + 16) / 116
    fx = fy + a / 500
    fz = fy - b / 200
    def inv(value: float) -> float:
        return value ** 3 if value ** 3 > 0.008856 else (value - 16 / 116) / 7.787
    x = 0.95047 * inv(fx)
    y = inv(fy)
    z = 1.08883 * inv(fz)
    r = 3.2406 * x - 1.5372 * y - 0.4986 * z
    g = -0.9689 * x + 1.8758 * y + 0.0415 * z
    blue = 0.0557 * x - 0.2040 * y + 1.0570 * z
    def gamma(channel: float) -> int:
        channel = max(0.0, min(1.0, channel))
        value = 12.92 * channel if channel <= 0.0031308 else 1.055 * channel ** (1 / 2.4) - 0.055
        return max(0, min(255, int(round(value * 255))))
    return (gamma(r), gamma(g), gamma(blue))


SHADING = palette_shading()
# dark / light are L* spans: how many lightness points one unit of the painting's ratio is worth on
# each side of the base. Spans, not multipliers, because a near-black dye has no proportional room --
# black at L* 8.4 scaled by 0.64 loses half a point and the whole ladder collapses into one band.
DEFAULT_SHADING = {"dark": None, "light": None, "shift": 0.0, "lift": 0.0, "chroma": 1.0,
                    "kd": 0.0, "kl": 0.0, "da_dark": 0.0, "db_dark": 0.0, "da_light": 0.0, "db_light": 0.0}


def shading_for(base: tuple[int, int, int], material: str = "fabric") -> dict:
    """How the studio shades this base colour, looked up by the dye family it sits in.

    The numbers come from fitting one hand-painted delivery, so they are measurements, not taste:
    the dark end keeps most of the painting's spread, the light end stays close to the base (a
    hand-painted highlight is barely brighter than the dye), and chroma falls towards both ends.
    A base that no family owns is blended from its three nearest families in CIELAB, so a new dye
    colour lands between known ones instead of out at the defaults.
    """
    table = json.loads(SHADING.read_text(encoding="utf-8")).get(material, {})
    if not table:
        return dict(DEFAULT_SHADING)
    palettes = load_palettes()["dye"]
    families = {}
    for name, ramp_hex in palettes.items():
        middle = hex_to_rgb(ramp_hex[len(ramp_hex) // 2])
        if name in table:
            families[name] = (_srgb_to_lab(middle), table[name])
    if not families:
        return dict(DEFAULT_SHADING)
    lab = _srgb_to_lab(base)
    ranked = sorted(families.items(), key=lambda item: sum((x - y) ** 2 for x, y in zip(lab, item[1][0])))
    if sum((x - y) ** 2 for x, y in zip(lab, ranked[0][1][0])) < 1.0:
        return dict(ranked[0][1][1])
    points = ranked[:3]
    weights = [1.0 / (sum((x - y) ** 2 for x, y in zip(lab, item[1][0])) + 1.0) for item in points]
    total = sum(weights)
    return {key: round(sum(weight * item[1][1][key] for weight, item in zip(weights, points)) / total, 4)
            for key in DEFAULT_SHADING}


def ramp_from_profile(base: tuple[int, int, int], ratios: list[float],
                      cool: float = 5.0, knobs: dict | None = None) -> list[tuple[int, int, int]]:
    """Target ramp in CIELAB built from the painting's own ratios plus the family's shading profile.

    Two ends of the painting are not the same gesture: a hand-painted shadow goes far darker than the
    dye while a hand-painted highlight barely leaves it. One multiplier for both ends therefore either
    greys the shadow or fluoresces the highlight, so the dark and light sides scale separately and the
    chroma follows a profile that falls off towards both ends (see shading_for).

    Without knobs the ramp is the unit profile: dark and light scale alike, chroma constant. That is
    the shape every other piece gets until its own delivery is measured.
    """
    shading = dict(DEFAULT_SHADING)
    shading.update(knobs or {})
    dark, light = shading["dark"], shading["light"]
    lift, chroma = shading["lift"], shading["chroma"]
    shift = shading.get("shift", 0.0)
    kd, kl = shading["kd"], shading["kl"]
    da_dark, db_dark = shading["da_dark"], shading["db_dark"]
    da_light, db_light = shading["da_light"], shading["db_light"]
    lightness, a, b = _srgb_to_lab(base)
    lowest, highest = min(ratios), max(ratios)
    span = max(1e-6, highest - lowest)
    if lightness >= 88.0 and not knobs:
        # 接近白的基色没有 L* 余量，硬压会把 5 档压成几乎同色；原版白色是靠偏冷的 b* 拉开层次的。
        out = []
        for ratio in ratios:
            t = (ratio - lowest) / span
            out.append(_lab_to_srgb((lightness - 3.0 * (1 - t), a - 2.0 * (1 - t), b - 9.0 * (1 - t))))
        return out
    dark = lightness if dark is None else dark
    light = lightness if light is None else light
    # shift 把整条阶梯相对染料中间档挪一段：手绘的中间档本来就不在染料的中间档上（黄色低约 6 点）。
    raw = [lightness + shift + (ratio - 1.0) * (dark if ratio <= 1.0 else light)
           + lift * max(0.0, 1.0 - ratio) for ratio in ratios]
    # 校准过的族允许贴到真实上限：手绘白色最高档在 L* 99.7，硬压到 96 会让白沙发整片同色。
    top_limit, bottom_limit = (100.0, 4.0) if knobs else (96.0, 5.0)
    if raw and max(raw) > top_limit:
        headroom = top_limit - lightness
        k = headroom / max(1e-6, max(raw) - lightness)
        raw = [lightness + (value - lightness) * k for value in raw]
    if raw and min(raw) < bottom_limit:
        floor_room = lightness - bottom_limit
        k = floor_room / max(1e-6, lightness - min(raw))
        raw = [lightness - (lightness - value) * k for value in raw]
    out = []
    for ratio, value in zip(ratios, raw):
        t = (ratio - lowest) / span
        # 彩度向两端收：亮端不收就是荧光（橙 #FF9032、亮蓝 #61D3F9），暗端不收就是一团饱和色块。
        profile = max(0.0, chroma * (1.0 - kd * (1.0 - t) ** 2 - kl * t ** 2))
        fade = 1.0
        if value > lightness and not knobs:
            fade = 1.0 - 0.30 * (value - lightness) / max(1e-6, 96.0 - lightness)
        # 色相沿档位线性挪：手绘稿不是同一个色相的五个明度，暗档偏一组 a*/b*、亮档偏另一组。
        warm_a = da_dark * (1.0 - t) + da_light * t
        warm_b = db_dark * (1.0 - t) + db_light * t
        if not knobs:
            warm_b -= cool * (1.0 - t)
        out.append(_lab_to_srgb((value, a * profile * fade + warm_a,
                                 b * profile * fade + warm_b)))
    return out


LADDER_STEP = 1.155
LADDER_BANDS = {"wood": 6, "fabric": 5}


def ladder_ratios(count: int, step: float = LADDER_STEP) -> list[float]:
    """Ratios of a geometric tonal ladder centred on 1.0, darkest to lightest.

    Used only when a delivery carries a flat mask instead of a painting: it synthesises the ladder
    the studio actually paints with, so the result matches the hand-painted pieces in tone.
    """
    middle = (count - 1) / 2
    return [round(step ** (index - middle), 4) for index in range(count)]

def effective_bands(image: Image.Image, pixels, min_share: float = 0.02):
    """Bands that carry real area, plus the area-weighted middle band.

    A painting often has a stray colour on an anti-aliased edge; counting that as a band makes the
    generator invent a step nobody painted. Bands under min_share of the slot are folded into the
    nearest neighbour, and the band whose cumulative area crosses half the slot is the mid tone --
    that is the only place the pixel distribution enters the maths.
    """
    bands, counts = slot_bands(image, pixels)
    if not bands:
        raise SystemExit('the slot carries no pixels')
    total = sum(counts.values())
    # 判据是位置不是面积：落在两档之间的低占比色是抗锯齿混合色，并掉；
    # 落在最暗/最亮两端的低占比色是美术画的缝线或高光，必须保留，它定义跨度。
    kept = [band for band in bands
            if band in (bands[0], bands[-1]) or counts[band] / total >= min_share]
    if not kept:
        kept = [max(counts, key=counts.get)]
    folded = {}
    for band in bands:
        if band in kept:
            continue
        target = min(kept, key=lambda candidate: abs(lum(candidate) - lum(band)))
        folded[target] = folded.get(target, 0) + counts[band]
    shares = {band: counts[band] + folded.get(band, 0) for band in kept}
    running = 0
    middle = kept[len(kept) // 2]
    for band in kept:
        running += shares[band]
        if running >= total / 2:
            middle = band
            break
    return kept, shares, middle

