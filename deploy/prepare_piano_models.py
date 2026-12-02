#!/usr/bin/env python3
r"""Rebuild the piano static assets from tools/deploy/model_sources/instruments/piano_recolor.bbmodel.

The artist's delivery is authority: the cabinet, the key well and all twenty-five keys are laid
out in the source, and the sheet already paints the two-tone white key. Everything below is
mechanical work the Blockbench file cannot express:

* centre the 41 px cabinet in the 48 px 3x2 footprint and align depth to PianoBlock's 0..6 px
  contract (the recolour source is 1 px deeper than the original art);
* turn the delivered floor and back wall into the OPEN key well from the design brief: floor top
  y 13.6, back wall front z 5.7, back wall bottom y 13.6;
* EXCLUDE the twenty-five authored keys from every static cell model -- a static key would remain
  behind when a player presses one, which is the whole problem this redesign solves;
* derive one white and one black SAMPLE from the authored keys and write them in pivot-local
  coordinates, so the renderer draws one sample at each centre PianoBlock computes;
* keep the item model a full STATIC keyboard, because the inventory has no per-key state.

The runtime owns the keyboard's x positions: PianoBlock.keyVisualCentre places every key and
PianoBlock.noteAt inverts the same formula, which is what lets a click land on the key it drew.
The art's own x positions are checked against that formula and against each other rather than
copied: the delivery places every sharp one seam to the right of the audio mapping (an E-start
keyboard), which would silently transpose the instrument.

Numerical contract (design/piano-art-brief.md, PianoBlock.java):
    pitch 2.3 px, white face width 2.2 px, black width 1.1 px, key gap 0.1 px.
    Key pivots are the artist's rear-bottom edges: white (y 14.4, z 4.0), black (y 15.1, z 4.0).
"""
from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "src/main/resources/assets/pastoral_home"
MODELS = ASSETS / "models/block"
SOURCES = ROOT / "tools/deploy/model_sources"
TEXTURES = ASSETS / "textures/block"
PIANO_BLOCK = ROOT / "src/main/java/com/pastoralhome/block/PianoBlock.java"
SOURCE = ROOT / "tools/deploy/model_sources/instruments/piano_recolor.bbmodel"
IMPORTER = ROOT / "tools/deploy/import_java_block_bbmodel.py"
BUILD = ROOT / "build/instrument_models"
RAW = BUILD / "piano_recolor_raw.json"
NORMALISED = BUILD / "piano_recolor_source.json"
TEX_DIR = BUILD / "piano_recolor_tex"
TEX_OUT = ROOT / "build/piano_recolor_cabinet.png"
GEOMETRY = BUILD / "piano_key_geometry.json"

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import recolor  # noqa: E402
import recolor_pieces  # noqa: E402
from block_item_model import block_item_model  # noqa: E402
from PIL import Image  # noqa: E402
from prepare_instrument_models import (  # noqa: E402
    cell_bounds, clamp_depth, extents, save, shift, split_model,
)

PIANO_COLUMNS = 3
PIANO_LAYERS = 2
# The cabinet's wood axis: one model per species, one texture per species, one tinted particle each.
# The mask the artist paints decides which texels move; palettes.json decides what they become.
WOODS = ("spruce", "oak", "birch", "dark_oak", "acacia", "cherry")
DEFAULT_WOOD = "spruce"
FOOTPRINT = PIANO_COLUMNS * 16.0
DEPTH_EPSILON = 0.05
SHELL_X_SHIFT = 16.0     # -13.5 source + 2.5 centred margin
SHELL_Z_SHIFT = -1.0     # recolour art is 1 px deeper than the original art
FLOOR_TOP_Y = 13.6
BACK_FRONT_Z = 5.7
BACK_BOTTOM_Y = 13.6
# Model pixels; the art is integer-ish but Blockbench writes floats, so compare with a tolerance.
TOLERANCE = 0.02
# Key centres are rounded to Blockbench's 0.1 px grid, so a centre can miss the formula by half a
# step (0.05 px) even when the art and PianoBlock agree.
POSITION_TOLERANCE = 0.1
# The two pedal boards, after the shell's +16 x / -1 z shift. The rear edge (against the cabinet)
# is the hinge; they are peeled out of the shell so the renderer can dip the front edge.
PEDAL_SOFT_X = (18.5, 22.5)
PEDAL_SUSTAIN_X = (25.5, 29.5)
PEDAL_Y = (1.0, 2.0)
PEDAL_Z = (1.0, 6.0)
PEDAL_PRESS_ANGLE_DEG = 5.7  # ~0.5 px dip over the 5 px board, matching the key press feel


def block_constants() -> dict:
    """The keyboard geometry PianoBlock owns; the art has to agree with it."""
    source = PIANO_BLOCK.read_text(encoding="utf-8")
    wanted = {
        "KEY_MIN_X": r"public static final double KEY_MIN_X = ([\d.-]+);",
        "KEY_MAX_X": r"public static final double KEY_MAX_X = ([\d.-]+);",
        "KEY_DEPTH": r"public static final double KEY_DEPTH = ([\d.-]+);",
        "BLACK_KEY_DEPTH": r"public static final double BLACK_KEY_DEPTH = ([\d.-]+);",
        "WHITE_KEY_PITCH": r"public static final double WHITE_KEY_PITCH = ([\d.-]+);",
        "WHITE_KEY_WIDTH": r"public static final double WHITE_KEY_WIDTH = ([\d.-]+);",
        "BLACK_KEY_WIDTH": r"public static final double BLACK_KEY_WIDTH = ([\d.-]+);",
        "WHITE_KEYS": r"private static final double WHITE_KEYS = ([\d.-]+);",
    }
    found = {}
    for name, pattern in wanted.items():
        match = re.search(pattern, source)
        if match is None:
            raise SystemExit(f"PianoBlock.java no longer declares {name}")
        found[name] = float(match.group(1))
    semitones = re.search(r"WHITE_SEMITONES = \{([^}]*)\}", source)
    if semitones is None:
        raise SystemExit("PianoBlock.java no longer declares WHITE_SEMITONES")
    found["semitones"] = [int(part) for part in semitones.group(1).split(",") if part.strip()]
    return found


def black_key_after(semitones: list[int], index: int) -> bool:
    return (semitones[index % len(semitones)] + 1) % 12 not in semitones


def black_key_boundaries(constants: dict) -> list[int]:
    return [boundary for boundary in range(1, int(constants["WHITE_KEYS"]))
            if black_key_after(constants["semitones"], boundary - 1)]


def normalise_art() -> None:
    """Fold the delivery's two 128 px sheets into the single texture the block model can carry.

    The Blockbench file paints the *face* sheet: slot red where a wood tone lives, and the art that
    is not recolourable (keys, ivory and black, music pages, green felt) everywhere else. The colour
    sheet holds the colourway: the same islands, each wood tone painted flat. Neither sheet alone is
    the block texture -- the colour sheet has no keys, the face sheet has no wood -- so the atlas is
    the composite: face sheet everywhere, colour sheet underneath the red.

    Reading only the colour sheet (what this did before) drops every island the artist did not
    repaint there, and the keyboard disappears from the game with no error anywhere.
    """
    data = json.loads(SOURCE.read_text(encoding="utf-8"))
    used = {face.get("texture") for element in data["elements"]
            for face in element.get("faces", {}).values() if face.get("texture") is not None}
    if len(used) != 1:
        raise SystemExit(f"the piano art must paint exactly one texture, got {sorted(used)}")
    used_index = used.pop()
    if not isinstance(used_index, int):
        raise SystemExit("unexpected non-index texture reference")

    import base64
    from io import BytesIO
    from PIL import Image

    def decode(entry: dict) -> Image.Image:
        return Image.open(BytesIO(base64.b64decode(entry["source"].split(",", 1)[1]))).convert("RGBA")

    face_sheet = decode(data["textures"][used_index])
    colour_sheet = decode(data["textures"][0]) if used_index != 0 else None
    atlas = face_sheet.copy()
    slot = (255, 0, 0)
    if colour_sheet is not None:
        if colour_sheet.size != face_sheet.size:
            raise SystemExit(f"sheets disagree {colour_sheet.size} vs {face_sheet.size}")
        art, paint = atlas.load(), colour_sheet.load()
        bleed = []
        for y in range(atlas.height):
            for x in range(atlas.width):
                r, g, b, a = art[x, y]
                if not a or (r, g, b) != slot:
                    continue
                pr, pg, pb, pa = paint[x, y]
                if pa:
                    art[x, y] = (pr, pg, pb, a)
                else:
                    bleed.append((x, y))
        # 遮罩在岛边缘比色板多出几个像素，色板那里没上色。用最近的上色档填，不另造颜色。
        for x, y in bleed:
            for radius in range(1, 25):
                found = None
                for dy in range(-radius, radius + 1):
                    for dx in range(-radius, radius + 1):
                        nx, ny = x + dx, y + dy
                        if not (0 <= nx < atlas.width and 0 <= ny < atlas.height):
                            continue
                        pr, pg, pb, pa = paint[nx, ny]
                        if pa:
                            found = (pr, pg, pb)
                            break
                    if found:
                        break
                if found:
                    art[x, y] = (*found, 255)
                    break
            else:
                raise SystemExit(f"the colour sheet paints nothing near the slot at {(x, y)}")
        if bleed:
            print(f"  mask bleeds {len(bleed)} px past the colour sheet; filled from the nearest tone")
    # The mask is the slot itself, written beside the atlas so recolor_pieces can read it.
    mask = Image.new("RGBA", atlas.size, (0, 0, 0, 0))
    mpx = mask.load()
    apx = face_sheet.load()
    for y in range(mask.height):
        for x in range(mask.width):
            r, g, b, a = apx[x, y]
            if a and (r, g, b) == slot:
                mpx[x, y] = (*slot, 255)
    if not any(mpx[x, y][3] for y in range(mask.height) for x in range(mask.width)):
        # 交付只有一张画稿（没有遮罩表）时，槽位改由元素尺寸判定：白键/黑键/书页/书面/铜件/木材。
        # 这不是猜颜色，只是声明“这块像素属于哪一类”，颜色仍由 recolor_engine 从画稿取。
        import recolor_engine
        mask = recolor_engine.build_mask(data, atlas.width, atlas.height)
        mpx = mask.load()
    mask.save(TEXTURES / "piano_recolor_mask.png")
    print(f"  mask -> {(TEXTURES / 'piano_recolor_mask.png').relative_to(ROOT)}")

    buffer = BytesIO()
    atlas.save(buffer, format="PNG")
    data["textures"] = [{"name": "piano_recolor",
                         "source": "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")}]
    for element in data["elements"]:
        for face in element.get("faces", {}).values():
            if face.get("texture") is not None:
                face["texture"] = 0
    NORMALISED.parent.mkdir(parents=True, exist_ok=True)
    NORMALISED.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8", newline="\n")


def import_recolor() -> dict:
    if not SOURCE.is_file():
        raise SystemExit(f"missing art source {SOURCE}")
    normalise_art()
    subprocess.run([
        sys.executable, str(IMPORTER), str(NORMALISED),
        "--model-out", str(RAW),
        "--texture-out", str(TEX_OUT),
        "--texture-dir", str(TEX_DIR),
        "--texture-name", "piano_recolor",
        "--texture-prefix", "piano_recolor",
    ], cwd=ROOT, check=True)
    return json.loads(RAW.read_text(encoding="utf-8"))


def is_key_element(element: dict) -> bool:
    """A key: thin, at key height, narrower than the key-bed floor and back wall."""
    low, high = element["from"], element["to"]
    return (float(low[1]) >= 14.3 and float(high[1]) <= 16.7
            and float(high[0]) - float(low[0]) <= 2.5)


def classify_keys(elements: list[dict]) -> tuple[list[dict], list[dict]]:
    whites = [element for element in elements
              if is_key_element(element) and float(element["to"][0]) - float(element["from"][0]) > 1.5]
    blacks = [element for element in elements
              if is_key_element(element) and float(element["to"][0]) - float(element["from"][0]) <= 1.5]
    if len(whites) != 15 or len(blacks) != 10:
        raise SystemExit(f"the art must lay out 15 white and 10 black keys, got {len(whites)}/{len(blacks)}")
    whites.sort(key=lambda element: float(element["from"][0]))
    blacks.sort(key=lambda element: float(element["from"][0]))
    return whites, blacks


def open_key_well(model: dict) -> None:
    """Turn the artist's solid key bed into the open slot the design brief specifies."""
    floors = [element for element in model["elements"]
              if abs(float(element["from"][1]) - 12.0) < 1e-6
              and abs(float(element["to"][1]) - 14.0) < 1e-6
              and float(element["to"][0]) - float(element["from"][0]) > 30.0]
    backs = [element for element in model["elements"]
             if abs(float(element["from"][1]) - 14.0) < 1e-6
             and abs(float(element["to"][1]) - 16.0) < 1e-6
             and float(element["to"][2]) >= 5.0]
    if len(floors) != 1 or len(backs) != 1:
        raise SystemExit(f"expected one key-well floor and one back wall, got {len(floors)}/{len(backs)}")
    floors[0]["to"][1] = FLOOR_TOP_Y
    backs[0]["from"][1] = BACK_BOTTOM_Y
    backs[0]["from"][2] = BACK_FRONT_Z


def axis_box(element: dict) -> tuple[float, float, float, float, float, float]:
    low, high = element["from"], element["to"]
    return (float(low[0]), float(low[1]), float(low[2]), float(high[0]), float(high[1]), float(high[2]))


def check_art_layout(whites: list[dict], blacks: list[dict], constants: dict) -> dict:
    """Prove the authored keys agree with PianoBlock, and record the art's own layout."""
    pitches = {(round(float(element["to"][0]) - float(element["from"][0]), 4),
                round(float(element["to"][1]) - float(element["from"][1]), 4),
                round(float(element["to"][2]) - float(element["from"][2]), 4)) for element in whites}
    if len(pitches) != 1:
        raise SystemExit(f"white keys are not one size: {sorted(pitches)}")
    white_width, white_thickness, white_length = next(iter(pitches))
    black_sizes = {(round(float(element["to"][0]) - float(element["from"][0]), 4),
                    round(float(element["to"][1]) - float(element["from"][1]), 4),
                    round(float(element["to"][2]) - float(element["from"][2]), 4)) for element in blacks}
    if len(black_sizes) != 1:
        raise SystemExit(f"black keys are not one size: {sorted(black_sizes)}")
    black_width, black_thickness, black_length = next(iter(black_sizes))
    if abs(white_width - constants["WHITE_KEY_WIDTH"]) > TOLERANCE:
        raise SystemExit(f"white key width {white_width} does not match PianoBlock "
                         f"{constants['WHITE_KEY_WIDTH']}")
    if abs(black_width - constants["BLACK_KEY_WIDTH"]) > TOLERANCE:
        raise SystemExit(f"black key width {black_width} does not match PianoBlock "
                         f"{constants['BLACK_KEY_WIDTH']}")
    centres = [(float(element["from"][0]) + float(element["to"][0])) / 2.0 for element in whites]
    pitches_px = [round(centres[index + 1] - centres[index], 4) for index in range(len(centres) - 1)]
    if any(abs(pitch - constants["WHITE_KEY_PITCH"]) > TOLERANCE for pitch in pitches_px):
        raise SystemExit(f"white key pitch drifted from PianoBlock: {sorted(set(pitches_px))}")
    first_left = float(whites[0]["from"][0])
    if abs(first_left - constants["KEY_MIN_X"]) > TOLERANCE:
        raise SystemExit(f"the art's first white key starts at {first_left}, PianoBlock says "
                         f"{constants['KEY_MIN_X']}")
    seams = [(float(whites[index]["to"][0]) + float(whites[index + 1]["from"][0])) / 2.0
             for index in range(len(whites) - 1)]
    for element in blacks:
        centre = (float(element["from"][0]) + float(element["to"][0])) / 2.0
        if min(abs(centre - seam) for seam in seams) > TOLERANCE:
            raise SystemExit(f"black key at {centre} does not straddle a white seam")
        if abs(float(element["from"][2]) - constants["BLACK_KEY_DEPTH"]) > TOLERANCE:
            raise SystemExit(f"black key front {element['from'][2]} does not match PianoBlock "
                             f"BLACK_KEY_DEPTH {constants['BLACK_KEY_DEPTH']}")
    # The art is authored in Blockbench's front view, where +x runs to the player's left, so its
    # positions are already in the frame the renderer draws in: note n lands on
    # KEY_MIN_X + KEY_MAX_X - centre(n). Comparing the art to *raw* note centres would read as a
    # one-key offset; comparing it here must match, or the drawn keyboard and the art have parted.
    span = constants["KEY_MIN_X"] + constants["KEY_MAX_X"]
    art_white = sorted(centres)
    drawn_white = sorted(span - (constants["KEY_MIN_X"] + (index + 0.5) * constants["WHITE_KEY_PITCH"])
                         for index in range(int(constants["WHITE_KEYS"])))
    art_black = sorted((float(element["from"][0]) + float(element["to"][0])) / 2.0 for element in blacks)
    # A boundary is "after white boundary-1", which is exactly PianoBlock's centre formula
    # keyVisualCentre: KEY_MIN_X + (seam + 1) * pitch with seam = boundary - 1.
    drawn_black = sorted(span - (constants["KEY_MIN_X"] + boundary * constants["WHITE_KEY_PITCH"])
                         for boundary in black_key_boundaries(constants))
    drift = 0.0
    for art, drawn, kind in ((art_white, drawn_white, "white"), (art_black, drawn_black, "black")):
        if len(art) != len(drawn):
            raise SystemExit(f"the art lays out {len(art)} {kind} keys, PianoBlock draws {len(drawn)}")
        for art_x, drawn_x in zip(art, drawn):
            drift = max(drift, abs(art_x - drawn_x))
    if drift > POSITION_TOLERANCE:
        raise SystemExit(f"the authored keys sit {drift:.3f} px off the drawn keyboard; the art and "
                         f"PianoBlock no longer describe the same instrument")
    return {
        "white_width_px": white_width,
        "white_thickness_px": white_thickness,
        "white_length_px": white_length,
        "black_width_px": black_width,
        "black_thickness_px": black_thickness,
        "black_length_px": black_length,
        "pitch_px": constants["WHITE_KEY_PITCH"],
        "first_white_left_px": first_left,
        "art_vs_drawn_max_px": round(drift, 4),
    }

def is_pedal_element(element: dict) -> bool:
    """The two pedal boards, after the shell shift: y 1..2, 4 px wide, z 1..6."""
    low, high = element.get("from"), element.get("to")
    if not low or not high:
        return False
    return (abs(low[1] - PEDAL_Y[0]) < 1e-6 and abs(high[1] - PEDAL_Y[1]) < 1e-6
            and abs((high[0] - low[0]) - (PEDAL_SOFT_X[1] - PEDAL_SOFT_X[0])) < 1e-6
            and abs(low[2] - PEDAL_Z[0]) < 1e-6 and abs(high[2] - PEDAL_Z[1]) < 1e-6)


def standalone_pedal_model(element: dict, kind: str) -> dict:
    """Peel one authored pedal board into a pivot-local mesh (rear edge at z=0).

    The renderer copies this onto both pedals and dips the front edge when stepped on, the same way
    the keys work. All face UVs come from the artist's board; nothing is invented here.
    """
    low, high = element["from"], element["to"]
    width = float(high[0]) - float(low[0])
    thickness = float(high[1]) - float(low[1])
    length = float(high[2]) - float(low[2])
    return {
        "parent": "minecraft:block/block",
        "ambientocclusion": True,
        "textures": {
            "bb_texture_0": "pastoral_home:block/piano_recolor",
            "particle": "pastoral_home:block/piano_recolor_particle",
        },
        "elements": [{
            "from": [round(-width / 2.0, 6), 0.0, round(-length, 6)],
            "to": [round(width / 2.0, 6), round(thickness, 6), 0.0],
            "faces": copy.deepcopy(element["faces"]),
            "name": f"piano_{kind}_pedal",
        }],
    }


def pedal_centre_x(element: dict) -> float:
    return (float(element["from"][0]) + float(element["to"][0])) / 2.0


def pivot_local(element: dict, pivot_y: float, pivot_z: float) -> dict:
    """One authored key moved so its rear-bottom centre sits at the model origin.

    The renderer draws the sample at a world pivot and rotates it about local +x; keeping the pivot
    at the origin means the same mesh serves every key with no per-key offset maths.
    """
    x0, y0, z0, x1, y1, z1 = axis_box(element)
    centre = (x0 + x1) / 2.0
    return {
        "from": [round(x0 - centre, 6), round(y0 - pivot_y, 6), round(z0 - pivot_z, 6)],
        "to": [round(x1 - centre, 6), round(y1 - pivot_y, 6), round(z1 - pivot_z, 6)],
        "faces": copy.deepcopy(element["faces"]),
    }


def key_model(sample: dict, name: str) -> dict:
    return {
        "parent": "minecraft:block/block",
        "ambientocclusion": True,
        "textures": {
            "bb_texture_0": "pastoral_home:block/piano_recolor",
            "particle": "pastoral_home:block/piano_recolor_particle",
        },
        "elements": [dict(copy.deepcopy(sample), name=name)],
    }


def item_key_element(sample: dict, centre_x: float, pivot: tuple[float, float], name: str) -> dict:
    """One sample standing at a keyboard centre in the static item model.

    The sample is pivot-local (rear-bottom centre on the origin), so the item model must put the
    pivot back where the art drew it. Placing the sample as-is dropped every key onto the
    front-bottom edge of the case: the inventory icon then showed the keyboard as a strip floating
    in front of the cabinet.
    """
    pivot_y, pivot_z = pivot
    element = copy.deepcopy(sample)
    element["from"] = [round(centre_x + float(sample["from"][0]), 6),
                       round(pivot_y + float(sample["from"][1]), 6),
                       round(pivot_z + float(sample["from"][2]), 6)]
    element["to"] = [round(centre_x + float(sample["to"][0]), 6),
                     round(pivot_y + float(sample["to"][1]), 6),
                     round(pivot_z + float(sample["to"][2]), 6)]
    element["name"] = name
    return element


def piano_blockstates() -> dict:
    """Facing/layer/column only. The wood axis is recolor_pieces' to expand, from the same parts."""
    parts = []
    for facing, rotation in (("north", 0), ("east", 90), ("south", 180), ("west", 270)):
        for layer in range(PIANO_LAYERS):
            for column in range(PIANO_COLUMNS):
                apply = {"model": f"pastoral_home:block/piano_l{layer}_c{column}"}
                if rotation:
                    apply["y"] = rotation
                parts.append({"when": {"facing": facing, "layer": str(layer), "column": str(column)},
                              "apply": apply})
    return {"multipart": parts}




def mirror_to_build(paths: list[Path]) -> None:
    build_resources = ROOT / "build/resources/main/assets/pastoral_home"
    if not build_resources.parent.parent.exists():
        print("  build/resources missing, nothing mirrored")
        return
    for path in paths:
        target = build_resources / path.relative_to(ASSETS)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        print(f"  mirrored {path.relative_to(ASSETS)}")


def main() -> None:
    constants = block_constants()
    pitch = constants["WHITE_KEY_PITCH"]
    raw = import_recolor()
    shifted = shift(copy.deepcopy(raw), SHELL_X_SHIFT, 0.0, SHELL_Z_SHIFT)
    whites, blacks = classify_keys(shifted["elements"])
    layout = check_art_layout(whites, blacks, constants)
    print(f"keyboard {constants['KEY_MIN_X']:g}..{constants['KEY_MAX_X']:g} px, "
          f"{len(whites)} white keys at {pitch:g} px pitch, white {layout['white_width_px']:g} px, "
          f"black {layout['black_width_px']:g} px")
    print(f"  the art's keys sit within {layout['art_vs_drawn_max_px']:g} px of the drawn keyboard")

    static = copy.deepcopy(shifted)
    static["elements"] = [element for element in static["elements"]
                          if not is_key_element(element)]
    if len(static["elements"]) != 11:
        raise SystemExit(f"expected 11 static shell elements, got {len(static['elements'])}")
    open_key_well(static)
    # Peel the two pedal boards out of the static shell: they become standalone meshes that the
    # renderer dips when a pedal is stepped on. A board left baked into the cell model would stay
    # flat while its animated copy moved, so it must not remain here.
    pedals = [element for element in static["elements"] if is_pedal_element(element)]
    if len(pedals) != 2:
        raise SystemExit(f"expected two pedal boards in the shell, got {len(pedals)}")
    static["elements"] = [element for element in static["elements"] if not is_pedal_element(element)]
    clamped = clamp_depth(static, DEPTH_EPSILON, 16.0 - DEPTH_EPSILON)
    x0, y0, z0, x1, y1, z1 = extents(static)
    if abs(x0 - 2.5) > 0.02 or abs(x1 - 45.5) > 0.02 or abs(y1 - 32.0) > 0.02:
        raise SystemExit(f"unexpected static piano extents: {(x0, y0, z0, x1, y1, z1)}")

    particle = TEX_OUT.with_name("piano_recolor_cabinet_particle.png")
    sources = {
        "piano_recolor": TEX_OUT,
        "piano_recolor_particle": particle,
    }
    written = []
    for name, source in sources.items():
        if not source.is_file():
            raise SystemExit(f"importer did not write {source}")
        target = TEXTURES / f"{name}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        written.append(target)
        print(f"wrote {target.relative_to(ROOT)}")
    # The palette sheets the previous delivery shipped are gone: the single 128 px atlas now
    # carries the cabinet, the key well and the painted keys.
    for stale in ("piano_recolor_tex1.png", "piano_recolor_tex2.png",
                  "piano_recolor_tex3.png", "piano_recolor_tex4.png"):
        path = TEXTURES / stale
        if path.is_file():
            path.unlink()
            print(f"removed stale {path.relative_to(ROOT)}")

    cells, warnings = split_model(static, keep_seam_faces=True)
    if warnings:
        raise SystemExit(f"piano geometry crosses depth cells: {warnings}")
    manifest = {"piano:depth_clamped": clamped}
    for (column, layer, row), elements in sorted(cells.items()):
        if row != 0:
            raise SystemExit(f"piano geometry leaked into depth row {row}")
        cell_model = copy.deepcopy(static)
        cell_model["elements"] = elements
        painted = {face["texture"] for element in elements for face in element["faces"].values()}
        for texture_key in list(cell_model["textures"]):
            if texture_key != "particle" and f"#{texture_key}" not in painted:
                cell_model["textures"].pop(texture_key, None)
        path = MODELS / f"piano_l{layer}_c{column}.json"
        save(path, cell_model)
        written.append(path)
        print(f"  piano_l{layer}_c{column}: {len(elements)} elements, bounds {cell_bounds(elements)}")
        manifest[f"piano:{layer}:{column}"] = {"elements": len(elements),
                                               "bounds": cell_bounds(elements)}

    white_pivot = (float(whites[0]["from"][1]), float(whites[0]["to"][2]))
    black_pivot = (float(blacks[0]["from"][1]), float(blacks[0]["to"][2]))
    white_sample = pivot_local(whites[0], *white_pivot)
    black_sample = pivot_local(blacks[0], *black_pivot)
    save(MODELS / "piano_white_key_standalone.json", key_model(white_sample, "piano_white_key"))
    save(MODELS / "piano_black_key_standalone.json", key_model(black_sample, "piano_black_key"))
    written += [MODELS / "piano_white_key_standalone.json", MODELS / "piano_black_key_standalone.json"]
    # Standalone pedal meshes. Sorted by centre x: soft board is 18.5..22.5 (centre 20.5),
    # sustain is 25.5..29.5 (centre 27.5). Local rear edge sits at z=0 for a hinge.
    pedals_by_x = sorted(pedals, key=pedal_centre_x)
    for kind, element in zip(("soft", "sustain"), (pedals_by_x[0], pedals_by_x[1])):
        save(MODELS / f"piano_{kind}_pedal_standalone.json", standalone_pedal_model(element, kind))
        written.append(MODELS / f"piano_{kind}_pedal_standalone.json")
        print(f"  piano_{kind}_pedal: centre x={pedal_centre_x(element):.2f}")
    save(GEOMETRY, {
        "pitch_px": pitch,
        "white_face_width_px": layout["white_width_px"],
        "black_width_px": layout["black_width_px"],
        "key_gap_px": round(pitch - layout["white_width_px"], 6),
        "white": {"pivot_y_px": float(whites[0]["from"][1]), "pivot_z_px": float(whites[0]["to"][2]),
                  "length_px": layout["white_length_px"], "thickness_px": layout["white_thickness_px"],
                  "dip_px": 0.4334},
        "black": {"pivot_y_px": float(blacks[0]["from"][1]), "pivot_z_px": float(blacks[0]["to"][2]),
                  "length_px": layout["black_length_px"], "thickness_px": layout["black_thickness_px"],
                  "dip_px": 0.4334},
        "well": {"floor_top_y_px": FLOOR_TOP_Y, "back_front_z_px": BACK_FRONT_Z,
                 "back_bottom_y_px": BACK_BOTTOM_Y},
        "art": layout,
    })

    item_model = copy.deepcopy(static)
    # The inventory/hand model has no key or pedal state, so it keeps the boards and shows the
    # whole keyboard: one sample per key at the same centres the world keyboard uses.
    item_model["elements"].extend(copy.deepcopy(pedals))
    for index in range(int(constants["WHITE_KEYS"])):
        centre = constants["KEY_MIN_X"] + (index + 0.5) * pitch
        item_model["elements"].append(item_key_element(white_sample, centre, white_pivot, "item_white_key"))
    for boundary in black_key_boundaries(constants):
        centre = constants["KEY_MIN_X"] + boundary * pitch
        item_model["elements"].append(item_key_element(black_sample, centre, black_pivot, "item_black_key"))
    # The neutral item model is a build input for the per-wood split, not a shipped asset: recolor_pieces
    # reads it from model_sources and writes one <wood>_item.json per wood.
    item_path = SOURCES / "models" / "piano_item.json"
    item_path.parent.mkdir(parents=True, exist_ok=True)
    save(item_path, block_item_model(item_model, label="piano"))
    written.append(item_path)
    save(ASSETS / "blockstates/piano.json", piano_blockstates())
    written.append(ASSETS / "blockstates/piano.json")
    # 木种变体不在这里展开：由 install_piano_species.py 逐套导入，入口见文件末尾。
    written.append(MODELS / "piano_oak_l0_c0.json")
    # The item definition and the icon proxy belong to recolor_pieces: it writes one per wood
    # (<wood>_piano), and norm-icons turns each into its GUI proxy.
    save(BUILD / "piano_manifest.json", manifest)
    for key, value in manifest.items():
        print(" ", key, value)

    if "--mirror" in sys.argv[1:]:
        mirror_to_build(written)


if __name__ == "__main__":
    main()
    # 单套导入完成后，逐木种安装各自交付的画稿（独立进程，避免本模块被递归调用）。
    if "--single" not in sys.argv[1:]:
        subprocess.run([sys.executable, str(ROOT / "tools/deploy/install_piano_species.py")],
                       cwd=str(ROOT), check=True)

