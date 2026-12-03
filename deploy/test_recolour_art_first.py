#!/usr/bin/env python3
"""Assert every recolour family ships the artist's own art, in that order.

The rule the families have to obey:
    1. if the artist delivered a tuned file for a colourway, the shipped texture is that file,
       byte for byte -- an algorithm may never re-derive it;
    2. only a colourway with no delivery may be generated, and then only through
       recolor.recolor_by_profile (asserted by test_recolor_engine.py).

This gate reads the deliveries under artwork/deliveries and the shipped atlases under src/, so it
fails on a silent re-bake of hand-painted art, which is exactly the regression it exists for.
"""
from __future__ import annotations

import base64
import io
import json
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
ART = ROOT / 'artwork/deliveries'
TEXTURES = ROOT / 'src/main/resources/assets/dwelling_craft/textures/block'

COLOURS = {'白色': 'white', '橙色': 'orange', '品红': 'magenta', '浅蓝': 'light_blue',
           '黄色': 'yellow', '浅绿': 'lime', '粉红': 'pink', '粉色': 'pink', '深灰': 'gray',
           '灰色': 'light_gray', '浅灰': 'light_gray', '青色': 'cyan', '紫色': 'purple',
           '深蓝': 'blue', '棕色': 'brown', '深绿': 'green', '红色': 'red', '黑色': 'black'}
SHAPES = {'1': 'sofa_single', '2': 'sofa_pair', '3': 'sofa_connector'}
WOODS = {'橡木': 'oak', '云杉木': 'spruce', '白桦木': 'birch', '丛林木': 'jungle',
         '金合欢木': 'acacia', '深色橡木': 'dark_oak', '樱花木': 'cherry', '红木': 'mangrove',
         '绯红木': 'crimson', '诡异木': 'warped', '苍白木': 'pale_oak'}

failures: list[str] = []


def fail(message: str) -> None:
    failures.append(message)


def embedded(path: Path) -> list[Image.Image]:
    data = json.loads(path.read_text(encoding='utf-8'))
    return [Image.open(io.BytesIO(base64.b64decode(entry['source'].split(',', 1)[1]))).convert('RGBA')
            for entry in data.get('textures', []) if str(entry.get('source', '')).startswith('data:')]


def same(a: Image.Image, b: Image.Image) -> bool:
    return a.size == b.size and a.tobytes() == b.tobytes()


def compare(delivery: Path, shipped: Path, label: str) -> None:
    if not shipped.is_file():
        fail(f'{label}: {shipped.name} is missing')
        return
    sheets = embedded(delivery)
    if not sheets:
        fail(f'{label}: {delivery.name} carries no image')
        return
    shipped_image = Image.open(shipped).convert('RGBA')
    if not any(same(sheet, shipped_image) for sheet in sheets):
        fail(f'{label}: shipped {shipped.name} is not the delivered art')


def sofa() -> None:
    folder = ART / 'sofa_artist'
    if not folder.is_dir():
        return
    for path in sorted(folder.glob('*.bbmodel')):
        stem = path.stem.replace('(', '').replace(')', '').replace(' ', '')
        digits = ''.join(ch for ch in stem if ch.isdigit())
        word = stem.rstrip('0123456789').replace('羊毛', '')
        colour, shape = COLOURS.get(word), SHAPES.get(digits[-1] if digits else '')
        if not colour or not shape:
            fail(f'sofa: cannot read {path.name}')
            continue
        compare(path, TEXTURES / f'{shape}_{colour}.png', f'sofa/{colour}/{shape}')


def beds() -> None:
    folder = ART / 'beds'
    if not folder.is_dir():
        return
    for path in sorted(folder.glob('*.bbmodel')):
        colour = COLOURS.get(path.stem.replace('羊毛', ''))
        if not colour:
            continue
        compare(path, TEXTURES / f'bed_{colour}.png', f'bed/{colour}')


def tables() -> None:
    folder = ART / 'tables'
    if not folder.is_dir():
        return
    for path in sorted(folder.glob('*.bbmodel')):
        wood = WOODS.get(path.stem.replace('拼接桌', ''))
        if not wood:
            continue
        compare(path, TEXTURES / f'table_tex0_{wood}.png', f'table/{wood}')


def parasols() -> None:
    folder = ART / 'parasol_original_canopy'
    if not folder.is_dir():
        return
    for path in sorted(folder.glob('parasol_*.png')):
        colour = path.stem.replace('parasol_', '')
        shipped = TEXTURES / f'parasol_{colour}.png'
        if not shipped.is_file():
            fail(f'parasol/{colour}: {shipped.name} is missing')
            continue
        if not same(Image.open(path).convert('RGBA'), Image.open(shipped).convert('RGBA')):
            fail(f'parasol/{colour}: shipped atlas is not the delivered canopy')


def pianos() -> None:
    """每个木种交付了整份模型（36 元素、自带 128 图集），出货图集必须就是那一张。"""
    folder = ART / 'piano'
    if not folder.is_dir():
        return
    for path in sorted(folder.glob('*.bbmodel')):
        wood = WOODS.get(path.stem.replace('钢琴', '').replace('_1', ''))
        if not wood:
            continue
        compare(path, TEXTURES / f'piano_recolor_{wood}.png', f'piano/{wood}')


for family in (sofa, beds, tables, parasols, pianos):
    family()

if failures:
    print('art-first rule is broken:')
    for message in failures:
        print('  - ' + message)
    raise SystemExit(1)
print('art-first rule holds: sofa, bed, table, parasol and piano ship the delivered atlases verbatim')