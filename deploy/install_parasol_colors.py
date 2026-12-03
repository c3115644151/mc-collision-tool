#!/usr/bin/env python3
"""Install the artist's parasol colourways: one block model per dye colour, shared geometry.

The delivery paints fifteen colours (white is missing from the archive) in one shape with three
textures each -- canopy, pole and stand. Geometry and every face UV are identical across the colours,
so the shape is stored once per pose (standing, fence-mounted) and each colour is a texture swap.

White is filled in from the delivered 灰色 canopy with the recolour engine so the block set stays
complete; it is marked provisional in the overrides manifest until the artist sends the real one.
"""
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/deploy'))
import recolor

ASSETS = ROOT / 'src/main/resources/assets/dwelling_craft'
MODELS = ASSETS / 'models/block'
BLOCKSTATES = ASSETS / 'blockstates'
ITEMS = ASSETS / 'items'
TEXTURES = ASSETS / 'textures/block'
SRC = ROOT / 'build/art_incoming/parasol_artist'
IMPORT = ROOT / 'build/parasol_import'

COLOURS = {'品红': 'magenta', '棕色': 'brown', '橙色': 'orange', '浅绿': 'lime', '浅蓝': 'light_blue',
           '深灰': 'gray', '深绿': 'green', '深蓝': 'blue', '灰色': 'light_gray', '粉色': 'pink',
           '紫色': 'purple', '红色': 'red', '青色': 'cyan', '黄色': 'yellow', '黑色': 'black'}
STAND_Y = 2.1844
FENCE_Y = -2.0
FACINGS = {'north': 0, 'east': 90, 'south': 180, 'west': 270}


def write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8',
                    newline='\n')


def shift(model: dict, dy: float) -> dict:
    """Move the whole model up by dy, including every element's rotation origin.

    The canopy and the legs are rotated boxes, so their position is decided by the pivot, not
    by the box alone. Lifting the boxes but leaving the pivots behind tilts each panel about a
    point two pixels below the canopy, which pulls the four panels apart at the centre: the
    seams this function used to create.
    """
    out = json.loads(json.dumps(model))
    for element in out['elements']:
        element['from'][1] = round(element['from'][1] + dy, 5)
        element['to'][1] = round(element['to'][1] + dy, 5)
        rotation = element.get('rotation')
        if rotation:
            rotation['origin'][1] = round(rotation['origin'][1] + dy, 5)
    return out



def import_colour(zh: str, colour: str) -> dict:
    IMPORT.mkdir(parents=True, exist_ok=True)
    model_out = IMPORT / f'parasol_{colour}.json'
    TEXTURES.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, str(ROOT / 'tools/deploy/import_java_block_bbmodel.py'),
                    str(SRC / f'{zh}遮阳伞.bbmodel'), '--model-out', str(model_out),
                    '--texture-out', str(TEXTURES / f'parasol_{colour}.png'),
                    '--texture-name', f'parasol_{colour}',
                    '--texture-dir', str(TEXTURES),
                    '--texture-prefix', f'parasol_{colour}'],
                   check=True, stdout=subprocess.DEVNULL)
    # The delivered sheets are installed verbatim, pixel for pixel: cloth, pale lining band,
    # outline and all. Their appearance is the artist's call, not this pipeline's.
    return json.loads(model_out.read_text(encoding='utf-8'))


def paint_white(source: str = 'light_gray') -> None:
    """White was absent from the delivery; recolour the grey canopy so the sixteen stay complete."""
    canopy = Image.open(TEXTURES / f'parasol_{source}.png').convert('RGBA')
    pixel = canopy.load()
    fabric = [(x, y) for y in range(canopy.height) for x in range(canopy.width) if pixel[x, y][3]]
    palette = recolor.load_palettes()['dye']['white']
    base = recolor.hex_to_rgb(palette[len(palette) // 2])
    recoloured, _report = recolor.recolor_by_profile(canopy, fabric, base, material='fabric')
    recoloured.save(TEXTURES / 'parasol_white.png')
    for suffix in ('_tex1', '_tex2'):
        Image.open(TEXTURES / f'parasol_{source}{suffix}.png').save(TEXTURES / f'parasol_white{suffix}.png')
    for kind in ('', '_fence'):
        Image.open(TEXTURES / f'parasol_{source}_particle.png').save(TEXTURES / f'parasol_white_particle.png')


def main() -> None:
    shapes = {}
    for zh, colour in COLOURS.items():
        model = import_colour(zh, colour)
        shapes[colour] = model
        print('imported', colour)
    paint_white()
    first = shapes['light_gray']
    stand = shift(first, STAND_Y)
    fence = shift(first, FENCE_Y)
    display = {'gui': {'rotation': [30, 225, 0], 'translation': [0, 0, 0], 'scale': [0.18, 0.18, 0.18]},
               'ground': {'rotation': [0, 0, 0], 'translation': [0, 2, 0], 'scale': [0.18, 0.18, 0.18]},
               'fixed': {'rotation': [0, 0, 0], 'translation': [0, 0, 0], 'scale': [0.18, 0.18, 0.18]},
               'thirdperson_righthand': {'rotation': [75, 45, 0], 'translation': [0, 2, 0], 'scale': [0.11, 0.11, 0.11]},
               'thirdperson_lefthand': {'rotation': [75, 45, 0], 'translation': [0, 2, 0], 'scale': [0.11, 0.11, 0.11]},
               'firstperson_righthand': {'rotation': [0, 225, 0], 'translation': [0, 3, 0], 'scale': [0.11, 0.11, 0.11]},
               'firstperson_lefthand': {'rotation': [0, 45, 0], 'translation': [0, 3, 0], 'scale': [0.11, 0.11, 0.11]}}
    write(MODELS / 'parasol_base.json', {**stand, 'display': display,
                                         'textures': {'bb_texture_0': 'dwelling_craft:block/parasol_light_gray',
                                                      'bb_texture_1': 'dwelling_craft:block/parasol_light_gray_tex1',
                                                      'bb_texture_2': 'dwelling_craft:block/parasol_light_gray_tex2',
                                                      'particle': 'dwelling_craft:block/parasol_light_gray_particle'}})
    write(MODELS / 'parasol_fence_base.json', {**fence, 'display': display,
                                               'textures': {'bb_texture_0': 'dwelling_craft:block/parasol_light_gray',
                                                            'bb_texture_1': 'dwelling_craft:block/parasol_light_gray_tex1',
                                                            'bb_texture_2': 'dwelling_craft:block/parasol_light_gray_tex2',
                                                            'particle': 'dwelling_craft:block/parasol_light_gray_particle'}})
    colours = list(COLOURS.values()) + ['white']
    for colour in colours:
        textures = {'bb_texture_0': f'dwelling_craft:block/parasol_{colour}',
                    'bb_texture_1': f'dwelling_craft:block/parasol_{colour}_tex1',
                    'bb_texture_2': f'dwelling_craft:block/parasol_{colour}_tex2',
                    'particle': f'dwelling_craft:block/parasol_{colour}_particle'}
        write(MODELS / f'{colour}_parasol.json', {'parent': 'dwelling_craft:block/parasol_base',
                                                  'textures': textures})
        write(MODELS / f'{colour}_parasol_fence.json', {'parent': 'dwelling_craft:block/parasol_fence_base',
                                                        'textures': textures})
        variants = {}
        for face, y in FACINGS.items():
            for mounted in (False, True):
                stem = f'{colour}_parasol_fence' if mounted else f'{colour}_parasol'
                variants[f'facing={face},fence_mounted={str(mounted).lower()}'] = {
                    'model': f'dwelling_craft:block/{stem}', **({'y': y} if y else {})}
        write(BLOCKSTATES / f'{colour}_parasol.json', {'variants': variants})
        write(ITEMS / f'{colour}_parasol.json', {
            'model': {'type': 'minecraft:select', 'property': 'minecraft:display_context',
                      'cases': [{'when': 'gui',
                                 'model': {'type': 'minecraft:model',
                                           'model': f'dwelling_craft:item_icons/{colour}_parasol/variant_0'}}],
                      'fallback': {'type': 'minecraft:model',
                                   'model': f'dwelling_craft:block/{colour}_parasol'}}})
        print('installed', colour)
    print('colours', len(colours))


if __name__ == '__main__':
    main()
