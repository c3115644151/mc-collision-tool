"""Mask helper for deliveries that ship without one.

The only recolouring path is recolor.py plus palettes.json: band i of a painting becomes band i of
the pinned vanilla ramp. This module keeps one job -- turn a delivery model and its atlas into the
slot mask (build_mask) when the artist did not paint one. The colour-transfer helpers that used to
live here derived a ramp from another piece of art, which mixes one model lighting into another
model texture; they are gone.
"""
import base64, io, json
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
TB = ROOT / "src/main/resources/assets/dwelling_craft/textures/block"
DELIVERY = ROOT / "tools/deploy/model_sources/instruments/piano_species"

WHITE_KEY = [2.2, 1.6, 4.0]
BLACK_KEY = [1.1, 1.5, 2.7]
SLOTS = {"wood": (255, 0, 0), "paper": (0, 0, 255), "cover": (0, 255, 0),
         "metal": (255, 255, 0), "white": (255, 0, 255), "black": (0, 255, 255)}


def lum(c):
    return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]


def decode(model, index=0):
    data = base64.b64decode(model["textures"][index]["source"].split(",", 1)[1])
    return Image.open(io.BytesIO(data)).convert("RGBA")


def slot_of(index, size):
    if size == WHITE_KEY:
        return "white"
    if size == BLACK_KEY:
        return "black"
    if index == 5:
        return "paper"
    if index == 6:
        return "cover"
    if index in (7, 8):
        return "metal"
    return "wood"


def element_size(element):
    return [round(element["to"][k] - element["from"][k], 2) for k in range(3)]


def build_mask(master, width, height):
    mask = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    paint = mask.load()
    for index, element in enumerate(master["elements"]):
        colour = SLOTS[slot_of(index, element_size(element))] + (255,)
        for face in element["faces"].values():
            x1, y1, x2, y2 = (int(round(v)) for v in face["uv"])
            for y in range(max(0, min(y1, y2)), min(height, max(y1, y2))):
                for x in range(max(0, min(x1, x2)), min(width, max(x1, x2))):
                    paint[x, y] = colour
    return mask


