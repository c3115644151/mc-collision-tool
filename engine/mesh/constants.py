"""Constants and parse caches the mesh modules share."""
from __future__ import annotations

TILE = 16.0
MAX_CELL = 512      # one texture may occupy this much of the atlas before it is scaled down
ATLAS_MAX = 4096    # the atlas never grows past this; shelf packing stops adding shelves
CELL_CENTER = (8.0, 8.0, 8.0)
FACE_SHADE = {"north": 0.4, "south": 0.4, "west": 0.6, "east": 0.65, "up": 1.0, "down": 1.0}
FACE_CORNERS = {
    "north": (("x1", "y1", "z0"), ("x1", "y0", "z0"), ("x0", "y0", "z0"), ("x0", "y1", "z0")),
    "south": (("x0", "y1", "z1"), ("x0", "y0", "z1"), ("x1", "y0", "z1"), ("x1", "y1", "z1")),
    "west": (("x0", "y1", "z0"), ("x0", "y0", "z0"), ("x0", "y0", "z1"), ("x0", "y1", "z1")),
    "east": (("x1", "y1", "z1"), ("x1", "y0", "z1"), ("x1", "y0", "z0"), ("x1", "y1", "z0")),
    "up": (("x0", "y1", "z0"), ("x0", "y1", "z1"), ("x1", "y1", "z1"), ("x1", "y1", "z0")),
    "down": (("x0", "y0", "z1"), ("x0", "y0", "z0"), ("x1", "y0", "z0"), ("x1", "y0", "z1")),
}
CELL_PROPS = ("layer", "column", "row")
_GEOMETRY: dict[str, tuple] = {}
_FACE_TEXTURES: dict[str, tuple] = {}
_MODEL_CACHE: dict[str, tuple[float, dict]] = {}
FACE_AXES = {
    "north": (0, 1), "south": (0, 1),
    "east": (2, 1), "west": (2, 1),
    "up": (0, 2), "down": (0, 2),
}
_BLOCKSTATE: dict[str, dict] = {}
_PARTS: dict[tuple, list] = {}
