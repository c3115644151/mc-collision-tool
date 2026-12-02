#!/usr/bin/env python3
"""Compare the shipped sofa colourways with the artist's hand-tuned delivery.

The delivery is a calibration sample, not a download: it stays out of the pack, and this report is
what 'the algorithm matches the artist' has to mean numerically. Two layers are measured per colour:

    1. texel error on the fabric slot (mean / p95 / max dE76) -- how far the shipped art sits from
       the reference, which is the only number a user can feel in game;
    2. band grammar -- how many distinct cloth bands each side has and where its lightness ladder
       starts and ends, because a matching ladder is what makes a repaint read as the same object.

The reference atlases live in build/art_incoming/sofa_artist/atlas and never enter src/.
"""
import json
import statistics
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/deploy'))
import recolor
import install_sofa_colors as sofa

REF = ROOT / 'build/art_incoming/sofa_artist/atlas'
TEXTURES = ROOT / 'src/main/resources/assets/pastoral_home/textures/block'
# 只比交付里真有同版式的形体：中段件的交付版只有 2 个盒、UV 布局不同，臂端则是我们自己切的，
# 拿它们的图集和交付比等于拿两张不同的图比，数字会虚高（lime 一年 1.6 一年 10.4 就是这么来的）。
SHAPES = ('sofa_single', 'sofa_pair')


def delta(a, b):
    la, lb = recolor._srgb_to_lab(a[:3]), recolor._srgb_to_lab(b[:3])
    return sum((x - y) ** 2 for x, y in zip(la[:3], lb[:3])) ** 0.5


def fabric_pixels(image):
    pixel = image.load()
    return [(x, y) for y in range(image.height) for x in range(image.width)
            if pixel[x, y][3] and sofa.is_fabric(pixel[x, y])]


def ladder(image, pixels):
    bands, shares, _middle = recolor.effective_bands(image, pixels)
    lightness = [round(recolor._srgb_to_lab(colour)[0], 1) for colour in bands]
    chroma = [((recolor._srgb_to_lab(colour)[1] ** 2 + recolor._srgb_to_lab(colour)[2] ** 2) ** 0.5)
              for colour in bands]
    return {'bands': len(bands), 'lightness': lightness,
            'chroma': round(statistics.mean(chroma), 1) if chroma else 0.0,
            'share': [round(shares[colour] / sum(shares.values()), 3) for colour in bands]}


def compare(shape, colour):
    reference_path = REF / f'{shape}_{colour}.png'
    shipped_path = TEXTURES / f'{shape}_{colour}.png'
    sketch_path = TEXTURES / f'{shape}.png'
    if not (reference_path.is_file() and shipped_path.is_file() and sketch_path.is_file()):
        return None
    reference = Image.open(reference_path).convert('RGBA')
    shipped = Image.open(shipped_path).convert('RGBA')
    if reference.size != shipped.size:
        # 交付图集与出货图集分辨率不同时，按最近邻对齐到出货尺寸再比；不然整行只能跳过。
        reference = reference.resize(shipped.size, Image.NEAREST)
    if reference.size != shipped.size:
        return {'error': f'{shape}: reference is {reference.size}, shipped is {shipped.size}'}
    mask = fabric_pixels(Image.open(sketch_path).convert('RGBA'))
    rp, sp = reference.load(), shipped.load()
    errors = [delta(rp[x, y], sp[x, y]) for x, y in mask if rp[x, y][3] and sp[x, y][3]]
    if not errors:
        return None
    errors.sort()
    return {'colour': colour, 'shape': shape,
            'dE_mean': round(statistics.mean(errors), 2),
            'dE_p95': round(errors[int(len(errors) * 0.95) - 1], 2),
            'dE_max': round(errors[-1], 2),
            'reference': ladder(reference, mask), 'shipped': ladder(shipped, mask)}


def main():
    rows, failures = [], []
    for shape in SHAPES:
        for colour in sofa.COLOURS:
            row = compare(shape, colour)
            if row is None:
                continue
            if 'error' in row:
                failures.append(row['error'])
            else:
                rows.append(row)
    worst = sorted(rows, key=lambda r: -r['dE_mean'])[:16]
    header = f'{"shape":<16}{"colour":<12}{"dE mean":>8}{"dE p95":>8}{"dE max":>8}{"bands":>10}{"L* ref":>26}{"L* ship":>26}'
    print(header)
    for row in worst:
        ref, ship = row['reference'], row['shipped']
        print(f'{row["shape"]:<16}{row["colour"]:<12}{row["dE_mean"]:>8}{row["dE_p95"]:>8}'
              f'{row["dE_max"]:>8}{str(ref["bands"]) + "/" + str(ship["bands"]):>10}'
              f'{str(ref["lightness"]):>26}{str(ship["lightness"]):>26}')
    for failure in failures:
        print(failure)
    by_colour = {}
    for row in rows:
        by_colour.setdefault(row['colour'], []).append(row['dE_mean'])
    summary = {colour: round(statistics.mean(values), 2) for colour, values in by_colour.items()}
    print('mean dE per colour:', json.dumps(dict(sorted(summary.items(), key=lambda kv: -kv[1]))))
    (ROOT / 'build/sofa_calibration_report.json').write_text(
        json.dumps(rows, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
