#!/usr/bin/env python3
"""Draw the parasol canopy exactly the way the game samples it: top-down, one pixel per
model unit, straight from the shipped model json and the shipped atlas.

Only the four horizontal canopy planes have an up face; up faces map u to +x and v to +z,
so the composite is a plain 2D projection -- no camera, no lighting, no guessing. Face
rotation is applied as a rotation of the sampled uv rect about its own centre.
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

import os

ROOT = Path(__file__).resolve().parents[2]
# The model and atlas directories can be redirected, so a past revision of the shipped
# assets can be drawn through the same code as today's.
ASSETS = Path(os.environ.get('PARASOL_MODELS') or ROOT / 'src/main/resources/assets/pastoral_home/models/block')
TEXTURES = Path(os.environ.get('PARASOL_TEXTURES') or ROOT / 'src/main/resources/assets/pastoral_home/textures/block')


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding='utf-8'))


def resolve(model: dict) -> tuple:
    elements, textures = [], {}
    links = [model]
    while links[-1].get('parent'):
        name = links[-1]['parent'].split(':')[-1].split('/')[-1]
        path = ASSETS / f'{name}.json'
        if not path.is_file():
            break
        links.append(load(path))
    for link in reversed(links):
        textures.update({k: v for k, v in link.get('textures', {}).items() if isinstance(v, str)})
        if 'elements' in link:
            elements = link['elements']
    return elements, textures


def canopy(model_name: str, out: Path, size: int = 470) -> None:
    elements, textures = resolve(load(ASSETS / f'{model_name}.json'))
    planes = []
    for element in elements:
        face = element.get('faces', {}).get('up')
        if not face:
            continue
        reference = textures.get((face.get('texture') or '').lstrip('#'))
        if not reference:
            continue
        path = TEXTURES / (reference.split(':')[-1].split('/')[-1] + '.png')
        if not path.is_file():
            continue
        planes.append((element, face, Image.open(path).convert('RGBA')))
    # Draw from the lowest plane up, so a part sitting under the canopy stays under it.
    planes.sort(key=lambda plane: plane[0]['to'][1])
    lo_x = min(plane[0]['from'][0] for plane in planes)
    hi_x = max(plane[0]['to'][0] for plane in planes)
    lo_z = min(plane[0]['from'][2] for plane in planes)
    hi_z = max(plane[0]['to'][2] for plane in planes)
    scale = size / max(hi_x - lo_x, hi_z - lo_z)
    width = int(round((hi_x - lo_x) * scale))
    height = int(round((hi_z - lo_z) * scale))
    buffer = np.zeros((height, width, 4), dtype=np.uint8)
    for element, face, texture in planes:
        x0, x1 = element['from'][0], element['to'][0]
        z0, z1 = element['from'][2], element['to'][2]
        u0, v0, u1, v1 = (float(value) for value in face['uv'])
        rotation = int(face.get('rotation', 0)) % 360
        atlas = np.array(texture)
        ath, atw = atlas.shape[:2]
        px0, px1 = int((x0 - lo_x) * scale), int((x1 - lo_x) * scale)
        pz0, pz1 = int((z0 - lo_z) * scale), int((z1 - lo_z) * scale)
        for py in range(pz0, pz1):
            for px in range(px0, px1):
                tu = (px + 0.5 - px0) / max(1, px1 - px0)
                tv = (py + 0.5 - pz0) / max(1, pz1 - pz0)
                if rotation == 90:
                    tu, tv = tv, 1.0 - tu
                elif rotation == 180:
                    tu, tv = 1.0 - tu, 1.0 - tv
                elif rotation == 270:
                    tu, tv = 1.0 - tv, tu
                su = (u0 + tu * (u1 - u0)) / 16.0 * atw
                sv = (v0 + tv * (v1 - v0)) / 16.0 * ath
                texel = atlas[int(np.clip(sv, 0, ath - 1)), int(np.clip(su, 0, atw - 1))]
                if texel[3] > 30:
                    buffer[py, px] = texel
    image = Image.fromarray(buffer, 'RGBA')
    background = Image.new('RGBA', image.size, (32, 34, 40, 255))
    background.alpha_composite(image)
    background.convert('RGB').save(out)
    print(f'canopy {model_name}: {len(planes)} planes, {width}x{height} px -> {out.name}')


if __name__ == '__main__':
    canopy(sys.argv[1] if len(sys.argv) > 1 else 'orange_parasol',
           Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / 'build/parasol_canopy_top.png')
