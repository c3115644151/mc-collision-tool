#!/usr/bin/env python3
"""Generate the party-lights dial wheel: base rings, sector highlights, brightness gauge.

The wheel carries two independent inputs: the cursor picks the program (an outer ring of sixteen
sectors, one glyph each) and the wheel scrolls brightness (an inner ring of twelve dots, lit from
the first one). Everything that never changes at runtime is baked here; the screen only blits the
base plus two highlight frames and draws a two-line label in the middle, so the in-game UI carries
no layout text.

Outputs (textures/gui/party_lights_dial/):
    wheel.png                 384x384 base (rings, separators, glyphs, twelve dots, centre disc)
    highlight_outer_00..15     one lit sector, everything else transparent
    highlight_inner_00..12     the first N dots lit (00 = none, 12 = all)
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 384
SS = 4  # supersample factor for anti-aliased edges
CENTER = SIZE / 2
R_OUTER_OUT = 188
R_OUTER_IN = 138
R_INNER_OUT = 128
R_INNER_IN = 84
R_CENTER = 72
DOT_RADIUS = (128 + 84) / 2
DOTS = 12

BACK = (24, 26, 22, 255)
RING_TOP = (52, 55, 46, 255)
RING_BOTTOM = (30, 32, 26, 255)
SEPARATOR = (16, 17, 14, 255)
GLYPH = (206, 200, 182, 255)
GLYPH_ACTIVE = (255, 250, 234, 255)
TICK = (74, 76, 62, 255)
TICK_ACTIVE = (255, 211, 122, 255)
TICK_GLOW = (255, 211, 122, 70)
SECTOR_ACTIVE = (255, 196, 104, 34)
SECTOR_ACTIVE_GLOW = (255, 206, 128, 58)
RIM_LIGHT = (86, 88, 74, 255)
CENTER_EDGE = (74, 70, 58, 255)
CENTER_FILL_TOP = (30, 31, 26, 255)
CENTER_FILL_BOTTOM = (14, 15, 12, 255)

PROGRAMS = 16
LEVELS = 13


def annulus_mask(r_out: float, r_in: float) -> Image.Image:
    mask = Image.new("L", (SIZE * SS, SIZE * SS), 0)
    draw = ImageDraw.Draw(mask)
    c = CENTER * SS
    draw.ellipse([c - r_out * SS, c - r_out * SS, c + r_out * SS, c + r_out * SS], fill=255)
    draw.ellipse([c - r_in * SS, c - r_in * SS, c + r_in * SS, c + r_in * SS], fill=0)
    return mask


def sector_mask(r_out: float, r_in: float, start_deg: float, end_deg: float) -> Image.Image:
    mask = Image.new("L", (SIZE * SS, SIZE * SS), 0)
    draw = ImageDraw.Draw(mask)
    c = CENTER * SS
    box = [c - r_out * SS, c - r_out * SS, c + r_out * SS, c + r_out * SS]
    draw.pieslice(box, start_deg, end_deg, fill=255)
    inner = [c - r_in * SS, c - r_in * SS, c + r_in * SS, c + r_in * SS]
    draw.ellipse(inner, fill=0)
    return mask


def downsample(image: Image.Image) -> Image.Image:
    return image.resize((SIZE, SIZE), Image.LANCZOS)


def paint(mask: Image.Image, colour: tuple[int, int, int, int]) -> Image.Image:
    layer = Image.new("RGBA", (SIZE * SS, SIZE * SS), (0, 0, 0, 0))
    layer.paste(Image.new("RGBA", layer.size, colour), (0, 0), mask)
    return layer


def paint_gradient(mask: Image.Image, top: tuple[int, int, int, int],
                   bottom: tuple[int, int, int, int]) -> Image.Image:
    """Fill a mask with a vertical gradient: one light source from the top makes the ring believable."""
    height = SIZE * SS
    ramp = Image.new("RGBA", (1, height))
    for y in range(height):
        t = y / (height - 1)
        ramp.putpixel((0, y), tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(4)))
    gradient = ramp.resize((SIZE * SS, height), Image.BILINEAR)
    layer = Image.new("RGBA", gradient.size, (0, 0, 0, 0))
    layer.paste(gradient, (0, 0), mask)
    return layer


def bevel(canvas: Image.Image, radius: float, inner_light: tuple[int, int, int, int],
          width: int = 2) -> None:
    """One bright arc on the lit side and one dark arc opposite: a turned metal edge."""
    draw = ImageDraw.Draw(canvas)
    c = CENTER * SS
    box = [c - radius * SS, c - radius * SS, c + radius * SS, c + radius * SS]
    draw.arc(box, 180, 360, fill=inner_light, width=int(width * SS))
    draw.arc(box, 0, 180, fill=(0, 0, 0, 90), width=int(width * SS))


def hairline(canvas: Image.Image, radius: float, colour: tuple[int, int, int, int],
             width: float = 1.0) -> None:
    c = CENTER * SS
    ImageDraw.Draw(canvas).ellipse(
        [c - radius * SS, c - radius * SS, c + radius * SS, c + radius * SS],
        outline=colour, width=max(1, int(width * SS)))


def tick_bar(canvas: Image.Image, angle_deg: float, radius: float, length: float, width: float,
             colour: tuple[int, int, int, int]) -> None:
    """A radial tick: a small bar lying along the spoke, not a blob."""
    c = CENTER * SS
    rad = math.radians(angle_deg)
    ux, uy = math.cos(rad), math.sin(rad)
    px, py = -uy, ux
    x0, y0 = c + (radius - length / 2) * SS * ux, c + (radius - length / 2) * SS * uy
    x1, y1 = c + (radius + length / 2) * SS * ux, c + (radius + length / 2) * SS * uy
    half = width / 2 * SS
    poly = [(x0 + px * half, y0 + py * half), (x1 + px * half, y1 + py * half),
            (x1 - px * half, y1 - py * half), (x0 - px * half, y0 - py * half)]
    ImageDraw.Draw(canvas).polygon(poly, fill=colour)


def contact_ring(canvas: Image.Image, radius: float, depth: float = 2.0,
                 alpha: int = 120) -> None:
    """贴地暗边：紧贴外缘两三个像素，游戏里才不会像贴纸浮在草地上。"""
    c = CENTER * SS
    for i in range(1, int(depth * SS) + 1):
        a = int(alpha * (1.0 - i / (depth * SS + 1)))
        r = radius + i
        ImageDraw.Draw(canvas).ellipse([c - r * SS, c - r * SS, c + r * SS, c + r * SS],
                                       outline=(0, 0, 0, a), width=1)


def circle_mask(radius: float) -> Image.Image:
    mask = Image.new("L", (SIZE * SS, SIZE * SS), 0)
    c = CENTER * SS
    ImageDraw.Draw(mask).ellipse([c - radius * SS, c - radius * SS, c + radius * SS, c + radius * SS],
                                 fill=255)
    return mask


def glyph(draw: ImageDraw.ImageDraw, index: int, cx: float, cy: float, scale: float,
          colour: tuple[int, int, int, int] = GLYPH) -> None:
    """Sixteen marks, one per program; drawn upright at the sector midpoint."""
    GLYPH = colour
    w = 5 * scale
    if index == 0:  # off: dotted circle
        draw.ellipse([cx - 11 * scale, cy - 11 * scale, cx + 11 * scale, cy + 11 * scale], outline=GLYPH, width=int(2 * scale))
        draw.line([cx - 8 * scale, cy + 8 * scale, cx + 8 * scale, cy - 8 * scale], fill=GLYPH, width=int(2 * scale))
    elif index == 1:  # solid: filled disc
        draw.ellipse([cx - 10 * scale, cy - 10 * scale, cx + 10 * scale, cy + 10 * scale], fill=GLYPH)
    elif index == 2:  # beacon: beam
        draw.polygon([(cx - 12 * scale, cy + 12 * scale), (cx + 12 * scale, cy + 12 * scale), (cx, cy - 14 * scale)], fill=GLYPH)
    elif index == 3:  # breath: two arcs
        draw.arc([cx - 14 * scale, cy - 14 * scale, cx + 14 * scale, cy + 14 * scale], 200, 340, fill=GLYPH, width=int(3 * scale))
        draw.arc([cx - 8 * scale, cy - 8 * scale, cx + 8 * scale, cy + 8 * scale], 200, 340, fill=GLYPH, width=int(3 * scale))
    elif index == 4:  # chase: three chevrons
        for k in range(3):
            x = cx - 10 * scale + k * 8 * scale
            draw.line([x, cy - 8 * scale, x + 5 * scale, cy, x, cy + 8 * scale], fill=GLYPH, width=int(2.5 * scale), joint="curve")
    elif index == 5:  # converge: arrows in
        draw.line([cx - 14 * scale, cy, cx - 2 * scale, cy], fill=GLYPH, width=int(2.5 * scale))
        draw.line([cx + 14 * scale, cy, cx + 2 * scale, cy], fill=GLYPH, width=int(2.5 * scale))
        draw.line([cx - 6 * scale, cy - 6 * scale, cx - 1 * scale, cy], fill=GLYPH, width=int(2.5 * scale))
        draw.line([cx - 6 * scale, cy + 6 * scale, cx - 1 * scale, cy], fill=GLYPH, width=int(2.5 * scale))
        draw.line([cx + 6 * scale, cy - 6 * scale, cx + 1 * scale, cy], fill=GLYPH, width=int(2.5 * scale))
        draw.line([cx + 6 * scale, cy + 6 * scale, cx + 1 * scale, cy], fill=GLYPH, width=int(2.5 * scale))
    elif index == 6:  # diverge: arrows out
        draw.line([cx - 2 * scale, cy, cx - 14 * scale, cy], fill=GLYPH, width=int(2.5 * scale))
        draw.line([cx + 2 * scale, cy, cx + 14 * scale, cy], fill=GLYPH, width=int(2.5 * scale))
        draw.line([cx - 9 * scale, cy - 6 * scale, cx - 14 * scale, cy], fill=GLYPH, width=int(2.5 * scale))
        draw.line([cx - 9 * scale, cy + 6 * scale, cx - 14 * scale, cy], fill=GLYPH, width=int(2.5 * scale))
        draw.line([cx + 9 * scale, cy - 6 * scale, cx + 14 * scale, cy], fill=GLYPH, width=int(2.5 * scale))
        draw.line([cx + 9 * scale, cy + 6 * scale, cx + 14 * scale, cy], fill=GLYPH, width=int(2.5 * scale))
    elif index == 7:  # cross: X
        draw.line([cx - 11 * scale, cy - 11 * scale, cx + 11 * scale, cy + 11 * scale], fill=GLYPH, width=int(3 * scale))
        draw.line([cx - 11 * scale, cy + 11 * scale, cx + 11 * scale, cy - 11 * scale], fill=GLYPH, width=int(3 * scale))
    elif index == 8:  # ripple: rings
        for r in (4, 8, 12):
            draw.ellipse([cx - r * scale, cy - r * scale, cx + r * scale, cy + r * scale], outline=GLYPH, width=int(1.8 * scale))
    elif index == 9:  # comet: dot + tail
        draw.ellipse([cx - 12 * scale, cy - 6 * scale, cx, cy + 6 * scale], fill=GLYPH)
        draw.line([cx, cy, cx + 13 * scale, cy - 7 * scale], fill=GLYPH, width=int(2.5 * scale))
    elif index == 10:  # heart
        draw.ellipse([cx - 11 * scale, cy - 9 * scale, cx - 1 * scale, cy + 3 * scale], fill=GLYPH)
        draw.ellipse([cx + 1 * scale, cy - 9 * scale, cx + 11 * scale, cy + 3 * scale], fill=GLYPH)
        draw.polygon([(cx - 11 * scale, cy - 1 * scale), (cx + 11 * scale, cy - 1 * scale), (cx, cy + 13 * scale)], fill=GLYPH)
    elif index == 11:  # rain: drops
        for dx in (-8, 0, 8):
            draw.line([cx + dx * scale, cy - 9 * scale, cx + dx * scale, cy + 5 * scale], fill=GLYPH, width=int(2.5 * scale))
    elif index == 12:  # strobe: zigzag
        draw.line([cx - 11 * scale, cy + 6 * scale, cx - 4 * scale, cy - 8 * scale, cx + 3 * scale, cy + 6 * scale, cx + 10 * scale, cy - 8 * scale], fill=GLYPH, width=int(2.5 * scale), joint="curve")
    elif index == 13:  # alternate: stripes
        for k in range(3):
            x = cx - 10 * scale + k * 8 * scale
            draw.rectangle([x, cy - 9 * scale, x + 4 * scale, cy + 9 * scale], fill=GLYPH)
    elif index == 14:  # meter: bars
        for k, h in enumerate((6, 12, 18)):
            x = cx - 10 * scale + k * 8 * scale
            draw.rectangle([x, cy + 9 * scale - h * scale, x + 5 * scale, cy + 9 * scale], fill=GLYPH)
    else:  # 15 ribbon: wave
        points = []
        for i in range(25):
            t = i / 24
            points.append((cx - 14 * scale + 28 * scale * t, cy + math.sin(t * math.pi * 2) * 9 * scale))
        draw.line(points, fill=GLYPH, width=int(3 * scale), joint="curve")


def build_base() -> Image.Image:
    canvas = Image.new("RGBA", (SIZE * SS, SIZE * SS), (0, 0, 0, 0))
    contact_ring(canvas, R_OUTER_OUT)
    # 先铺一整块底盘：两条环之间、以及内环到中心盘之间的缝隙必须是实心的，否则游戏里会透出背后的世界。
    canvas.alpha_composite(paint_gradient(circle_mask(R_OUTER_OUT), (36, 38, 31, 255), (19, 20, 16, 255)))
    outer = annulus_mask(R_OUTER_OUT, R_OUTER_IN)
    inner = annulus_mask(R_INNER_OUT, R_INNER_IN)
    # 光照统一从上往下：外环比内环亮一档，让"两层环"一眼分得开。
    canvas.alpha_composite(paint_gradient(outer, RING_TOP, RING_BOTTOM))
    inner_top = tuple(int(channel * 0.78) for channel in RING_TOP[:3]) + (255,)
    inner_bottom = tuple(int(channel * 0.78) for channel in RING_BOTTOM[:3]) + (255,)
    canvas.alpha_composite(paint_gradient(inner, inner_top, inner_bottom))
    draw = ImageDraw.Draw(canvas)
    c = CENTER * SS
    # 扇区分隔：正好压在边界上的一条暗缝，就这一条。
    # 旧版在 1.4 个"半扇区"处再画一条淡高光 —— 算出来偏了 15.75°，几乎整格，于是每格内部都
    # 拖出一条浅色丝线，游戏里看着像"格子错位 + 格内一条绿线"。边界的立体感交给圆盘倒角，
    # 不再靠错位的侧光。
    for i in range(PROGRAMS):
        angle = -90 + i * (360.0 / PROGRAMS)
        rad = math.radians(angle)
        draw.line(
            [c + R_OUTER_IN * SS * math.cos(rad), c + R_OUTER_IN * SS * math.sin(rad),
             c + R_OUTER_OUT * SS * math.cos(rad), c + R_OUTER_OUT * SS * math.sin(rad)],
            fill=SEPARATOR, width=max(1, int(1.8 * SS)))
    # 边界发丝线 + 上下倒角
    hairline(canvas, R_OUTER_OUT, RIM_LIGHT, 1.0)
    bevel(canvas, R_OUTER_OUT, (120, 118, 100, 255), 1)
    hairline(canvas, R_OUTER_IN, (0, 0, 0, 110), 1.0)
    hairline(canvas, R_INNER_OUT, (0, 0, 0, 90), 1.0)
    hairline(canvas, R_INNER_IN, (0, 0, 0, 110), 1.0)
    bevel(canvas, R_INNER_IN, (74, 72, 60, 255), 1)
    # 外环十六个节目字形
    for i in range(PROGRAMS):
        angle = -90 + (i + 0.5) * (360.0 / PROGRAMS)
        rad = math.radians(angle)
        radius = (R_OUTER_OUT + R_OUTER_IN) / 2
        glyph(draw, i, c + radius * SS * math.cos(rad), c + radius * SS * math.sin(rad), SS * 0.66)
    # 内环十二个亮度点：亮度是"点亮几个点"的量表，所以点是数得出来的圆点，不是刻度条
    for level in range(DOTS):
        angle = -90 + level * (360.0 / DOTS)
        rad = math.radians(angle)
        cx_dot = c + DOT_RADIUS * SS * math.cos(rad)
        cy_dot = c + DOT_RADIUS * SS * math.sin(rad)
        draw.ellipse([cx_dot - 4.2 * SS, cy_dot - 4.2 * SS, cx_dot + 4.2 * SS, cy_dot + 4.2 * SS], fill=TICK)
    # 中心圆盘：深色渐变 + 一圈细边，文字压在上面也不糊
    canvas.alpha_composite(paint_gradient(circle_mask(R_CENTER), CENTER_FILL_TOP, CENTER_FILL_BOTTOM))
    hairline(canvas, R_CENTER, CENTER_EDGE, 1.4)
    bevel(canvas, R_CENTER, (96, 92, 78, 200), 1)
    return downsample(canvas)


def build_outer(index: int) -> Image.Image:
    start = -90 + index * (360.0 / PROGRAMS) + 1.0
    end = -90 + (index + 1) * (360.0 / PROGRAMS) - 1.0
    canvas = Image.new("RGBA", (SIZE * SS, SIZE * SS), (0, 0, 0, 0))
    # Translucent fill so the baked glyph underneath stays readable, plus a bright arc on the rim.
    # 两段式高亮：整扇一层淡淡的琥珀，靠外缘的一条更亮（光从环外打进来），再加内外两道亮弧。
    canvas.alpha_composite(paint(sector_mask(R_OUTER_OUT, R_OUTER_IN, start, end), SECTOR_ACTIVE))
    canvas.alpha_composite(paint(
        sector_mask(R_OUTER_OUT - 5, (R_OUTER_OUT + R_OUTER_IN) / 2, start + 1.5, end - 1.5),
        SECTOR_ACTIVE_GLOW))
    draw = ImageDraw.Draw(canvas)
    c = CENTER * SS
    outer_box = [c - R_OUTER_OUT * SS, c - R_OUTER_OUT * SS, c + R_OUTER_OUT * SS, c + R_OUTER_OUT * SS]
    inner_box = [c - R_OUTER_IN * SS, c - R_OUTER_IN * SS, c + R_OUTER_IN * SS, c + R_OUTER_IN * SS]
    draw.arc(outer_box, start, end, fill=GLYPH_ACTIVE, width=int(2.6 * SS))
    draw.arc(inner_box, start, end, fill=TICK_ACTIVE, width=int(1.4 * SS))
    angle = -90 + (index + 0.5) * (360.0 / PROGRAMS)
    rad = math.radians(angle)
    radius = (R_OUTER_OUT + R_OUTER_IN) / 2
    glyph(draw, index, c + radius * SS * math.cos(rad), c + radius * SS * math.sin(rad), SS * 0.66,
          GLYPH_ACTIVE)
    return downsample(canvas)


def build_inner(count: int) -> Image.Image:
    """count 个点被点亮：0 就是全灭，12 就是满格。"""
    canvas = Image.new("RGBA", (SIZE * SS, SIZE * SS), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    c = CENTER * SS
    for level in range(count):
        angle = -90 + level * (360.0 / DOTS)
        rad = math.radians(angle)
        x = c + DOT_RADIUS * SS * math.cos(rad)
        y = c + DOT_RADIUS * SS * math.sin(rad)
        draw.ellipse([x - 9.5 * SS, y - 9.5 * SS, x + 9.5 * SS, y + 9.5 * SS], fill=TICK_GLOW)
        draw.ellipse([x - 5.6 * SS, y - 5.6 * SS, x + 5.6 * SS, y + 5.6 * SS], fill=TICK_ACTIVE)
    return downsample(canvas)


GLYPH_TILE = 48


def build_glyph_tile(index: int) -> Image.Image:
    """One program glyph on its own transparent tile, for the single-lamp card.

    <p>The card used to print the mode as text; the wheel drew the same four ideas as line art.
    Two vocabularies for one concept. The tiles come from the very same {@code glyph()} the wheel
    uses, scaled so a 14-unit glyph fills the tile, so a player who learned the wheel reads the
    card without a legend — and a new program only needs one drawing.
    """
    canvas = Image.new("RGBA", (GLYPH_TILE * SS, GLYPH_TILE * SS), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    # 字形按 28 个单位宽画（±14），所以一个 tile 就是一个字形的"画框"，边距随尺寸等比。
    unit = GLYPH_TILE * SS / (28.0 / 0.66)
    glyph(draw, index, GLYPH_TILE * SS / 2, GLYPH_TILE * SS / 2, unit)
    # downsample() 是给整张轮盘的（固定缩到 SIZE），单字 tile 要缩到自己的尺寸。
    return canvas.resize((GLYPH_TILE, GLYPH_TILE), Image.LANCZOS)


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    out = root / "src" / "main" / "resources" / "assets" / "pastoral_home" / "textures" / "gui" / "party_lights_dial"
    out.mkdir(parents=True, exist_ok=True)
    build_base().save(out / "wheel.png")
    for index in range(PROGRAMS):
        build_glyph_tile(index).save(out / f"glyph_{index:02d}.png")
    for index in range(PROGRAMS):
        build_outer(index).save(out / f"highlight_outer_{index:02d}.png")
    for level in range(DOTS + 1):
        build_inner(level).save(out / f"highlight_inner_{level:02d}.png")
    print(f"wrote {1 + 2 * PROGRAMS + LEVELS} textures to {out}")


if __name__ == "__main__":
    main()
