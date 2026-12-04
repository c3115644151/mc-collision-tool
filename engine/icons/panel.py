"""Vanilla slot and panel pixels, assembled from the client jar's own GUI sprites."""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from engine import project as project_paths

ROOT = project_paths.ROOT

VANILLA_SLOT_REL = ("assets/minecraft/textures/gui/sprites/container/slot.png")
SLOT_PIXELS = 18  # vanilla AbstractContainerMenu.SLOT_SIZE: 1px bevel + 16px icon area
PANEL_REL = "assets/minecraft/textures/gui/container/inventory.png"
PANEL_SPRITE = (176, 166)   # vanilla container panel size
PANEL_FRAME = 4             # 1px black outline + 3px light/shadow edge
PANEL_PAD = 7               # vanilla container: the slot sprite starts 7px inside the panel
PANEL_BODY = (0xC6, 0xC6, 0xC6, 255)

def vanilla_slot_png() -> bytes:
    """The vanilla container slot sprite (18x18, bevelled), as PNG bytes.

    The grid draws exactly this sprite so a cell is the game's slot, not a grey
    rectangle that merely looks similar: dark #373737 on the top/left, white on the
    bottom/right, #8b8b8b fill, icon occupying the inner 16x16.

    Read from the NeoForm transformed assets when present (that is the game's own
    copy); otherwise synthesise the same 18 pixels so the tuner still renders the
    correct bevel on a machine without that checkout.
    """
    cached = getattr(vanilla_slot_png, "_cache", None)
    if cached is not None:
        return cached
    for candidate in sorted(ROOT.glob("build/*/neoForm*/steps/transformSource/transformed/"
                                      + VANILLA_SLOT_REL)):
        if candidate.is_file():
            cached = candidate.read_bytes()
            vanilla_slot_png._cache = cached
            return cached
    image = Image.new("RGBA", (SLOT_PIXELS, SLOT_PIXELS), (0x8B, 0x8B, 0x8B, 255))
    pixels = image.load()
    for index in range(SLOT_PIXELS):
        pixels[index, 0] = (0x37, 0x37, 0x37, 255)          # top edge
        pixels[0, index] = (0x37, 0x37, 0x37, 255)          # left edge
        pixels[index, SLOT_PIXELS - 1] = (255, 255, 255, 255)  # bottom edge
        pixels[SLOT_PIXELS - 1, index] = (255, 255, 255, 255)  # right edge
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    cached = buf.getvalue()
    vanilla_slot_png._cache = cached
    return cached

def vanilla_panel_png(rows: int, cols: int) -> bytes:
    """A container panel of rows x cols vanilla slots, as PNG bytes.

    The sidebar shows icons "inside one GUI" instead of as loose cards: the panel is
    the vanilla container frame (the same 1px black outline, 3px light edge, #c6c6c6
    body and #555555 inner shadow as textures/gui/container/inventory.png) and the
    slots are the vanilla slot sprite tiled on the same 18px lattice the game uses.

    Verified against the game: the 3x9 main inventory grid of inventory.png is exactly
    the slot sprite tiled at 18px, so a tiled grid is the game's grid, not an
    approximation of it.
    """
    cache = getattr(vanilla_panel_png, "_cache", None)
    if cache is None:
        cache = {}
        vanilla_panel_png._cache = cache
    rows = max(1, min(64, int(rows)))
    cols = max(1, min(12, int(cols)))
    key = (rows, cols)
    if key in cache:
        return cache[key]
    width = PANEL_PAD * 2 + SLOT_PIXELS * cols
    height = PANEL_PAD * 2 + SLOT_PIXELS * rows
    panel = Image.new("RGBA", (width, height), PANEL_BODY)
    frame = None
    for candidate in sorted(ROOT.glob("build/*/neoForm*/steps/transformSource/transformed/"
                                      + PANEL_REL)):
        if candidate.is_file():
            candidate_image = Image.open(candidate).convert("RGBA")
            if candidate_image.size == (256, 256):
                frame = candidate_image.crop((0, 0, PANEL_SPRITE[0], PANEL_SPRITE[1]))
                break
    if frame is not None:
        pw, ph = PANEL_SPRITE
        edge = PANEL_FRAME
        inner_w, inner_h = width - 2 * edge, height - 2 * edge
        # 四角原样搬，四条边按最近邻拉伸即可（每条边沿自身方向是纯色带，拉伸等于平铺）。
        panel.paste(frame.crop((0, 0, edge, edge)), (0, 0))
        panel.paste(frame.crop((pw - edge, 0, pw, edge)), (width - edge, 0))
        panel.paste(frame.crop((0, ph - edge, edge, ph)), (0, height - edge))
        panel.paste(frame.crop((pw - edge, ph - edge, pw, ph)), (width - edge, height - edge))
        panel.paste(frame.crop((edge, 0, pw - edge, edge)).resize((inner_w, edge), Image.NEAREST),
                    (edge, 0))
        panel.paste(frame.crop((edge, ph - edge, pw - edge, ph)).resize((inner_w, edge), Image.NEAREST),
                    (edge, height - edge))
        panel.paste(frame.crop((0, edge, edge, ph - edge)).resize((edge, inner_h), Image.NEAREST),
                    (0, edge))
        panel.paste(frame.crop((pw - edge, edge, pw, ph - edge)).resize((edge, inner_h), Image.NEAREST),
                    (width - edge, edge))
    slot = Image.open(io.BytesIO(vanilla_slot_png())).convert("RGBA")
    for row in range(rows):
        for col in range(cols):
            panel.alpha_composite(slot, (PANEL_PAD + col * SLOT_PIXELS,
                                         PANEL_PAD + row * SLOT_PIXELS))
    buffer = io.BytesIO()
    panel.save(buffer, format="PNG")
    data = buffer.getvalue()
    cache[key] = data
    return data

def png_response(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()
