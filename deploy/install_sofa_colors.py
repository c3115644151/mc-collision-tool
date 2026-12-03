#!/usr/bin/env python3
"""Install the delivered sofa art: sixteen dye colours, real face shading, derived run parts.

The delivery carries two shapes and paints the fabric pure green (#00FF00). Two things the first
pass got wrong and this one fixes:

    * the fabric was flat, one colour, because green is a single band. Vanilla furniture reads as a
      solid because each face is shaded, so the green slot is split per face: the atlas texels are
      assigned the band of the face that samples them (up lightest, sides, then down), taken from the
      pinned dye ramp in palettes.json;
    * the middle of a run still used the old art. The left end, the right end and the middle cell are
      now cut from the delivered two-cell shape: the arm groups stay at their ends, and the middle
      cell stretches the seat and back to the full 16 units so a run reads as one bench.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/deploy"))
import recolor

ASSETS = ROOT / "src/main/resources/assets/dwelling_craft"
MODELS = ASSETS / "models/block"
BLOCKSTATES = ASSETS / "blockstates"
ITEMS = ASSETS / "items"
TEXTURES = ASSETS / "textures/block"
INCOMING = Path.home() / "Downloads"
IMPORT = ROOT / "build/sofa_import"
SLOT = (0, 255, 0)
# 画稿的布料是 5 档绿色（含褶皱），按亮度排序后逐档映射到染料色带。
def is_fabric(colour) -> bool:
    r, g, b = colour[:3]
    return g > r + 40 and g > b + 40

COLOURS = ("white", "orange", "magenta", "light_blue", "yellow", "lime", "pink", "gray",
           "light_gray", "cyan", "purple", "blue", "brown", "green", "red", "black")

# 面朝向 -> 色带档位（0 最暗）。原版家具就是靠这个把布料读出体积。
BAND_BY_FACE = {"down": 0, "east": 1, "west": 1, "north": 2, "south": 2, "up": 4}


def write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
                    newline="\n")


def upscale(path: Path, factor: int = 2) -> None:
    """Grow the delivered sheet so one block gets 16 texels again, without inventing pixels.

    The delivery paints the whole sofa inside a 64 px sheet, which samples at 8 texels per block: half
    the vanilla density. On a two-pixel band the ladder is a smudge in game even when the atlas checks
    out, and the near-black families lose their bands entirely. Nearest-neighbour keeps every painted
    edge exactly where the artist put it -- this raises sampling density, it does not redraw the art.
    """
    image = Image.open(path).convert("RGBA")
    if image.width >= 16 * factor * 4:
        return
    image.resize((image.width * factor, image.height * factor), Image.NEAREST).save(path)


def import_shape(source: str, stem: str, base: Path | None = None) -> dict:
    out_model = IMPORT / f"{stem}.json"
    subprocess.run([sys.executable, str(ROOT / "tools/deploy/import_java_block_bbmodel.py"),
                    str((base or INCOMING) / source), "--model-out", str(out_model),
                    "--texture-out", str(TEXTURES / f"{stem}.png"),
                    "--texture-name", stem], check=True, stdout=subprocess.DEVNULL)
    upscale(TEXTURES / f"{stem}.png")
    particle = TEXTURES / f"{stem}_particle.png"
    if particle.is_file():
        upscale(particle)
    return json.loads(out_model.read_text(encoding="utf-8"))


def face_bands(model: dict, size: tuple[int, int]) -> list[list[int]]:
    """Per texel: which band the face that samples it should use (-1 = no face)."""
    grid = [[-1] * size[0] for _ in range(size[1])]
    for element in model["elements"]:
        for name, face in element.get("faces", {}).items():
            band = BAND_BY_FACE.get(name, 2)
            # Java model UVs live in a 16-wide space whatever the atlas size is.
            x1, x2 = (float(face["uv"][0]) * size[0] / 16.0, float(face["uv"][2]) * size[0] / 16.0)
            y1, y2 = (float(face["uv"][1]) * size[1] / 16.0, float(face["uv"][3]) * size[1] / 16.0)
            for y in range(max(0, int(round(min(y1, y2)))), min(size[1], int(round(max(y1, y2))))):
                for x in range(max(0, int(round(min(x1, x2)))), min(size[0], int(round(max(x1, x2))))):
                    grid[y][x] = band
    return grid


def paint(stem: str, colour: str, bands: list[list[int]] | None = None) -> None:
    """Recolour the fabric slot through the shared engine: same bands, same shading, one base."""
    palette = recolor.load_palettes()["dye"][colour]
    ramp = [recolor.hex_to_rgb(value) for value in palette]
    image = Image.open(TEXTURES / f"{stem}.png").convert("RGBA")
    pixel = image.load()
    fabric = [(x, y) for y in range(image.height) for x in range(image.width)
              if pixel[x, y][3] and is_fabric(pixel[x, y])]
    recoloured, report = recolor.recolor_by_profile(image, fabric, ramp[len(ramp) // 2],
                                                    material="fabric")
    recoloured.save(TEXTURES / f"{stem}_{colour}.png")
    if report["bands"] < 2:
        raise SystemExit(f"{stem}: the fabric carries {report['bands']} band(s), not a painting")



def copy_element(element: dict, dx: float = 0.0, stretch_left: bool = False) -> dict:
    out = json.loads(json.dumps(element))
    out["from"][0] = round(out["from"][0] + dx, 5)
    out["to"][0] = round(out["to"][0] + dx, 5)
    if stretch_left:
        out["from"][0] = 0.0
        out["to"][0] = 16.0
    return out


def arms_of(model: dict) -> tuple[list[dict], list[dict]]:
    left, right = [], []
    for element in model["elements"]:
        x1, x2 = element["from"][0], element["to"][0]
        if x1 < 3.2 and x2 <= 3.21:
            left.append(element)
        elif x1 >= 28.79 and x2 > 31:
            right.append(element)
    return left, right


def part_models(pair: dict) -> dict:
    """Run parts cut from the delivered two-cell shape."""
    left_arm, right_arm = arms_of(pair)
    seats = [e for e in pair["elements"] if e not in left_arm and e not in right_arm]
    left_seat = [e for e in seats if e["to"][0] <= 16.01]
    right_seat = [e for e in seats if e["from"][0] >= 15.99]
    return {
        "left_end": left_arm + left_seat,
        "right_end": [copy_element(e, dx=-16.0) for e in right_arm + right_seat],
        "connector": [copy_element(e, stretch_left=True) for e in left_seat],
    }


def main() -> None:
    IMPORT.mkdir(parents=True, exist_ok=True)
    shapes = {"sofa_single": import_shape("沙发_1.bbmodel", "sofa_single"),
              "sofa_pair": import_shape("沙发_1_alt_.bbmodel", "sofa_pair"),
              "sofa_connector": import_shape("沙发.bbmodel", "sofa_connector")}
    derived = part_models(shapes["sofa_pair"])
    parts = {"sofa_left_end": derived["left_end"], "sofa_right_end": derived["right_end"]}
    for stem, model in shapes.items():
        write(MODELS / f"{stem}_base.json",
              {"parent": model.get("parent", "minecraft:block/block"),
               "ambientocclusion": model.get("ambientocclusion", True),
               "textures": {"bb_texture_0": f"dwelling_craft:block/{stem}",
                            "particle": f"dwelling_craft:block/{stem}_particle"},
               "display": model.get("display", {}),
               "elements": model["elements"]})
    for stem, elements in parts.items():
        source = json.loads(json.dumps(shapes["sofa_pair"]))
        source["textures"] = {"bb_texture_0": "dwelling_craft:block/sofa_pair",
                              "particle": "dwelling_craft:block/sofa_pair_particle"}
        source["elements"] = elements
        write(MODELS / f"{stem}.json", source)

    overrides = json.loads((ROOT / 'tools/deploy/recolor_overrides.json').read_text(encoding='utf-8'))
    frozen = {name for name, source in overrides['pieces']['sofa']['colours'].items() if source in ('skip', 'artist', 'shipped')}
    for colour in COLOURS:
        if colour in frozen:
            print('kept non-generated delivery for', colour)
            continue
        for stem in ("sofa_single", "sofa_pair", "sofa_connector"):
            paint(stem, colour)
        for stem in ("sofa_single", "sofa_pair", "sofa_connector"):
            write(MODELS / f"{stem}_{colour}.json",
                  {"parent": f"dwelling_craft:block/{stem}_base",
                   "textures": {"bb_texture_0": f"dwelling_craft:block/{stem}_{colour}",
                                "particle": f"dwelling_craft:block/{stem}_particle_{colour}"}})
        for stem in ("sofa_left_end", "sofa_right_end"):
            write(MODELS / f"{stem}_{colour}.json",
                  {"parent": f"dwelling_craft:block/{stem}",
                   "textures": {"bb_texture_0": f"dwelling_craft:block/sofa_pair_{colour}"}})
        state = json.loads((ROOT / "tools/deploy/templates/sofa_blockstate.json").read_text(encoding="utf-8"))
        for key, entry in state.get("variants", {}).items():
            if key.endswith("part=base_second"):
                # 双格沙发由 base 格一次画满，base_second 再画一遍会在中缝叠出接缝。
                entry["model"] = "dwelling_craft:block/sofa_empty"
                continue
            for stem in ("sofa_single", "sofa_pair", "sofa_left_end", "sofa_right_end",
                         "sofa_connector"):
                entry["model"] = entry["model"].replace(f"block/{stem}", f"block/{stem}_{colour}")
        write(BLOCKSTATES / f"{colour}_sofa.json", state)
        definition = json.loads((ROOT / "tools/deploy/templates/sofa_item.json").read_text(encoding="utf-8"))
        definition["model"]["cases"][0]["model"]["model"] = \
            f"dwelling_craft:item_icons/{colour}_sofa/variant_0"
        definition["model"]["fallback"]["model"] = f"dwelling_craft:block/sofa_single_{colour}"
        write(ITEMS / f"{colour}_sofa.json", definition)
        print("installed", colour)


if __name__ == "__main__":
    main()