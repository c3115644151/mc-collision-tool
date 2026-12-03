#!/usr/bin/env python3
"""Install the artist's hand-tuned sofa colourways over the generated ones.

Only run this once the delivery is cleared for shipping: it writes into src/ and replaces the
algorithm's output. Until then the delivery lives in build/art_incoming/sofa_artist as the calibration
reference that report_sofa_calibration.py measures the generator against.

Each colour ships three shapes (single 12 cubes, pair 14 cubes, middle 2 cubes). Shape geometry is
shared across colours only while every face's UV matches; the delivery draws the middle piece at twice
the pixel density for three colours, so those keep their own elements instead of hanging off the base.
The two arm ends are cut from the delivered pair model, and the delivered art is copied verbatim --
no recolouring runs here: these files are the calibration ground truth, not a generated variant.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/deploy'))
import install_sofa_colors as base

SRC = ROOT / 'artwork/deliveries/sofa_artist'
COLOURS = {'品红': 'magenta', '棕色': 'brown', '橙色': 'orange', '浅绿': 'lime', '浅蓝': 'light_blue',
           '深灰': 'gray', '深绿': 'green', '深蓝': 'blue', '灰色': 'light_gray', '白色': 'white',
           '粉色': 'pink', '紫色': 'purple', '红色': 'red', '青色': 'cyan', '黄色': 'yellow',
           '黑色': 'black'}
SHAPES = {'1': 'sofa_single', '2': 'sofa_pair', '3': 'sofa_connector'}


def parse(name: str) -> tuple[str, str]:
    stem = name.replace('.bbmodel', '').replace('(', '').replace(')', '').replace(' ', '')
    digits = ''.join(c for c in stem if c.isdigit())
    word = stem.rstrip('0123456789').replace('羊毛', '')
    return COLOURS[word], SHAPES[digits[-1]]


def uv_signature(model: dict) -> tuple:
    """Everything that has to match before two colours can share one element list."""
    return tuple((tuple(e['from']), tuple(e['to']),
                  tuple(sorted((k, tuple(v['uv'])) for k, v in e['faces'].items())))
                 for e in model['elements'])


def import_one(path: Path, shape: str, colour: str) -> dict:
    out_model = ROOT / f'build/sofa_artist_import/{shape}_{colour}.json'
    out_model.parent.mkdir(parents=True, exist_ok=True)
    out_texture = base.TEXTURES / f'{shape}_{colour}.png'
    subprocess.run([sys.executable, str(ROOT / 'tools/deploy/import_java_block_bbmodel.py'),
                    str(path), '--model-out', str(out_model),
                    '--texture-out', str(out_texture),
                    '--texture-name', f'{shape}_{colour}'],
                   check=True, stdout=subprocess.DEVNULL)
    built = out_texture.with_name(out_texture.stem + '_particle.png')
    if built.is_file():
        built.replace(base.TEXTURES / f'{shape}_particle_{colour}.png')
    return json.loads(out_model.read_text(encoding='utf-8'))


def main() -> None:
    files = sorted(SRC.glob('*.bbmodel'))
    groups: dict[str, dict[str, Path]] = {}
    for path in files:
        colour, shape = parse(path.name)
        groups.setdefault(shape, {})[colour] = path
    hashes: dict[str, dict[str, str]] = {}
    for shape, per_colour in groups.items():
        imported = {}
        for colour, path in per_colour.items():
            imported[colour] = import_one(path, shape, colour)
            hashes.setdefault(shape, {})[colour] = hashlib.sha256(
                (base.TEXTURES / f'{shape}_{colour}.png').read_bytes()).hexdigest()[:16]
        shared = len({uv_signature(model) for model in imported.values()}) == 1
        others = [colour for colour in imported if colour != 'white']
        if not shared:
            print(f'{shape}: UVs differ for {", ".join(others)}; keeping per-colour elements')
        for colour, model in imported.items():
            textures = {'bb_texture_0': f'dwelling_craft:block/{shape}_{colour}',
                        'particle': f'dwelling_craft:block/{shape}_particle_{colour}'}
            base.write(base.MODELS / f'{shape}_{colour}.json',
                       {'parent': f'dwelling_craft:block/{shape}_base', 'textures': textures}
                       if shared else {**model, 'textures': textures})
        base_model = base.MODELS / f'{shape}_base.json'
        if shared:
            geometry = imported['white']
            base.write(base_model,
                       {'parent': geometry.get('parent', 'minecraft:block/block'),
                        'ambientocclusion': geometry.get('ambientocclusion', True),
                        'textures': {'bb_texture_0': f'dwelling_craft:block/{shape}_white',
                                     'particle': f'dwelling_craft:block/{shape}_particle_white'},
                        'display': geometry.get('display', {}),
                        'elements': geometry['elements']})
        elif base_model.exists():
            base_model.unlink()  # nothing parents it once every colour carries its own elements
        print('installed', shape, len(per_colour))
    manifest_path = ROOT / 'tools/deploy/recolor_overrides.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    manifest['pieces']['sofa']['sha256'] = hashes
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
    print('recorded hashes for', sum(len(v) for v in hashes.values()), 'atlases')
    pair = json.loads((ROOT / 'build/sofa_artist_import/sofa_pair_white.json').read_text(encoding='utf-8'))
    parts = base.part_models(pair)
    parts.pop('connector', None)  # the delivered middle piece owns sofa_connector_<colour>
    for stem, elements in parts.items():
        model = json.loads(json.dumps(pair))
        model['textures'] = {'bb_texture_0': 'dwelling_craft:block/sofa_pair_white',
                             'particle': 'dwelling_craft:block/sofa_pair_particle_white'}
        model['elements'] = elements
        base.write(base.MODELS / f'{stem}.json', model)
        print('derived', stem, len(elements))


if __name__ == '__main__':
    main()