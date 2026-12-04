"""atlas layer of the mesh engine (see ARCHITECTURE.md)."""
from __future__ import annotations

import functools
import io
import json
import math
import re
from pathlib import Path
from PIL import Image

from engine import project as project_paths
from engine.project import ROOT, resolve_texture

from engine.mesh.constants import ATLAS_MAX, MAX_CELL
from engine.mesh.files import resolve_ref, texture_image
def element_refs(elements: list, textures: dict) -> list[str]:
    refs: list[str] = []
    for element in elements or []:
        for face in (element.get("faces") or {}).values():
            ref = resolve_ref(textures, face.get("texture", ""))
            if ref and ref not in refs:
                refs.append(ref)
    return refs
def atlas_for_refs(refs: list[str]) -> tuple[Image.Image | None, dict, tuple[int, int]]:
    """Shelf-pack textures, each cell keeping its own aspect ratio.

    Cells are not square and not uniform: a 32x16 plank and a 16x16 frame both need their own
    pixels, and uv is expressed in the 0..16 space regardless, so the mapping goes through the
    packed rectangle instead of a shared cell size. There is no texture-count ceiling either -- a
    twelve-element board with twelve distinct textures used to lose faces past the eighth.
    """
    images = []
    for ref in refs:
        path = resolve_texture(ROOT, ref)
        if path is None or not Path(path).is_file():
            continue
        try:
            images.append((ref, texture_image(Path(path))))
        except Exception:
            continue
    if not images:
        return None, {}, (0, 0)
    sized = []
    for ref, image in images:
        width, height = image.size
        scale = min(1.0, MAX_CELL / max(width, height, 1))
        if scale < 1.0:
            image = image.resize((max(1, int(width * scale)), max(1, int(height * scale))), Image.NEAREST)
        sized.append((ref, image))
    placements: dict[str, tuple[int, int, int, int]] = {}
    x = 0
    y = 0
    shelf = 0
    width_total = 0
    for ref, image in sized:
        if x + image.width > ATLAS_MAX:
            x = 0
            y += shelf
            shelf = 0
        placements[ref] = (x, y, image.width, image.height)
        x += image.width
        width_total = max(width_total, x)
        shelf = max(shelf, image.height)
    height_total = y + shelf
    atlas = Image.new("RGBA", (max(1, width_total), max(1, height_total)), (0, 0, 0, 0))
    for ref, image in sized:
        px, py, _, _ = placements[ref]
        atlas.alpha_composite(image, (px, py))
    return atlas, placements, atlas.size
def atlas_for(model: dict) -> tuple[Image.Image | None, dict, tuple[int, int]]:
    refs = element_refs(model.get("elements") or [], model.get("textures") or {})
    return atlas_for_refs(refs)
