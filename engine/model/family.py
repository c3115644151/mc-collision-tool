"""Colour-family wiring: one palette entry -> submodel, blockstate and item definition.

A dyed or wood-varied piece is three artifacts per colour, and every family wrote those three by
hand: a child model that only swaps textures, a blockstate that repeats it across facings (and
parts), and an item definition that points at the block model until the icon pass rewrites it.
The differences between families are data, not logic -- the palette key, whether the geometry is
derived from the authored model or already stored per part, and the order the colour and the part
appear in the resource id. Family holds that data; write_family does the writing.

Two texture modes, because the families name their atlas differently:

* direct   -- the authored model keeps one atlas slot (bb_texture_0), so the child names
              <base>_<colour> outright and repeats the shared <base>_particle.
* inherit  -- each part already has its own texture keys, so the child keeps every key and only
              appends _<colour> to the file name of each non-particle entry.

Blockstates come in the two shapes Minecraft offers: variants for a piece that only turns (one
entry per facing), multipart for a piece whose parts must be selected as well.

Scope: a family here is "one colour -> one blockstate plus one item". Canopy and rug stay bespoke
on purpose -- the canopy skips a dye and deletes artifacts it used to write, and the rug is indexed
by connection mask rather than by facing; folding either in would turn this module into a switch
board.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from engine.model import recolor

DEFAULT_FACINGS: dict[str, int | None] = {"north": None, "east": 90, "south": 180, "west": 270}
NAMESPACE = "dwelling_craft"


@dataclass(frozen=True)
class Family:
    """What a colour family needs to know about itself.

    base      authored piece (sleeping_bag); also the particle prefix in direct mode
    palette   dye or wood -- the key recolor.load_palettes() returns
    geometry  stored geometry name; empty means it is derived from <base>.json
    parts     multipart name -> geometry name, when one piece is assembled from several
    facings   facing -> y rotation (None when the pose needs no rotation)
    blockstate  variants or multipart
    name      resource-id template; receives colour, base, geometry and single
    item      item-model template; empty means "the same id as the model"
    """
    base: str
    palette: str = "dye"
    geometry: str = ""
    parts: dict[str, str] | None = None
    facings: dict[str, int | None] = field(default_factory=lambda: dict(DEFAULT_FACINGS))
    blockstate: str = "variants"
    name: str = "{base}_{colour}"
    item: str = ""

    @property
    def single(self) -> str:
        if self.parts:
            return self.parts.get("single", next(iter(self.parts.values())))
        return self.geometry or self.base


def write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
                    newline="\n")


def derived_geometry(assets: Path, family: Family) -> dict:
    """Publish <geometry>.json holding the authored elements and one atlas slot.

    Idempotent: the first run reads the authored model, later runs read the geometry this
    function replaced it with.
    """
    models = assets / "models/block"
    source = models / f"{family.geometry}.json"
    if not source.is_file():
        source = models / f"{family.base}.json"
    authored = json.loads(source.read_text(encoding="utf-8"))
    geometry = {
        "parent": "minecraft:block/block",
        "textures": {
            "bb_texture_0": f"{NAMESPACE}:block/{family.base}",
            "particle": f"{NAMESPACE}:block/{family.base}_particle",
        },
        "elements": authored["elements"],
    }
    write(models / f"{family.geometry}.json", geometry)
    return geometry


def child_textures(assets: Path, family: Family, geometry: str, colour: str) -> dict[str, str]:
    if family.geometry:
        return {
            "bb_texture_0": f"{NAMESPACE}:block/{family.base}_{colour}",
            "particle": f"{NAMESPACE}:block/{family.base}_particle",
        }
    source = json.loads((assets / "models/block" / f"{geometry}.json").read_text(encoding="utf-8"))
    textures = dict(source["textures"])
    for key, value in textures.items():
        if key != "particle":
            textures[key] = f"{NAMESPACE}:block/{value.rsplit('/', 1)[-1]}_{colour}"
    return textures


def blockstate_for(family: Family, entries: list[tuple[str, str, str, int | None]]) -> dict:
    """entries: (facing, part, model, rotation) in write order."""
    if family.blockstate == "variants":
        variants: dict[str, dict] = {}
        for facing, _part, model, rotation in entries:
            apply: dict = {"model": f"{NAMESPACE}:block/{model}"}
            if rotation is not None:
                apply["y"] = rotation
            variants[f"facing={facing}"] = apply
        return {"variants": variants}
    multipart = []
    for facing, part, model, rotation in entries:
        when = {"facing": facing}
        if family.parts:
            when["part"] = part
        multipart.append({"when": when, "apply": apply_for(model, rotation)})
    return {"multipart": multipart}


def apply_for(model: str, rotation: int | None) -> dict:
    apply: dict = {"model": f"{NAMESPACE}:block/{model}"}
    if rotation:
        apply["y"] = rotation
    return apply


def write_family(assets: Path, family: Family) -> dict[str, int]:
    """Write every per-colour artifact for one family, and report what was written."""
    models = assets / "models/block"
    blockstates = assets / "blockstates"
    items = assets / "items"
    for directory in (models, blockstates, items):
        directory.mkdir(parents=True, exist_ok=True)

    elements = len(derived_geometry(assets, family)["elements"]) if family.geometry else 0
    colours = list(recolor.load_palettes()[family.palette])
    parts = family.parts or {family.single: family.geometry or family.base}
    single = family.single
    for colour in colours:
        written: list[tuple[str, str]] = []
        for part, geometry in parts.items():
            model = family.name.format(base=family.base, colour=colour, geometry=geometry,
                                       single=single)
            write(models / f"{model}.json", {
                "parent": f"{NAMESPACE}:block/{geometry}",
                "textures": child_textures(assets, family, geometry, colour),
            })
            written.append((part, model))
        entries = [(facing, part, model, rotation)
                   for facing, rotation in family.facings.items()
                   for part, model in written]
        block_file = f"{colour}_{family.base}"
        write(blockstates / f"{block_file}.json", blockstate_for(family, entries))
        item_template = family.item or family.name
        item_model = item_template.format(base=family.base, colour=colour, geometry=single,
                                          single=single)
        write(items / f"{block_file}.json", {
            "model": {"type": "minecraft:model", "model": f"{NAMESPACE}:block/{item_model}"},
        })
    return {"geometry_elements": elements, "colours": len(colours), "parts": len(parts)}
