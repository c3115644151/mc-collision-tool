#!/usr/bin/env python3
"""Fit the dye-family shading table against the artist's sofa delivery.

The mapping from knobs to a ladder is linear once kd/kl are zero: lightness is
base + shift + (ratio-1)*span, and a*/b* are chroma*base + hue ramp. So each family is solved with
least squares instead of a random walk -- the search used to land on different answers every run and
once produced a black ladder that ran backwards (dark span negative).

After the solve the result is projected back into the shapes a painter would accept: dark and light
spans must be non-negative (a ladder that runs darker as it gets lighter is not a ladder), and when a
band still sits too close to its neighbour the spans are scaled up until MIN_DE/MIN_DL hold. The
reported numbers come from asking the engine itself for the ladder, the same call the generator makes.
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/deploy'))
import recolor
import install_sofa_colors as sofa

REF = ROOT / 'build/art_incoming/sofa_artist/atlas'
TEXTURES = ROOT / 'src/main/resources/assets/pastoral_home/textures/block'
TABLE = ROOT / 'tools/deploy/palette_shading.json'
MIN_DE = 3.5
MIN_DL = 1.5


def setup():
    sketch = Image.open(TEXTURES / 'sofa_single.png').convert('RGBA')
    pixel = sketch.load()
    mask = [(x, y) for y in range(sketch.height) for x in range(sketch.width)
            if pixel[x, y][3] and sofa.is_fabric(pixel[x, y])]
    bands, _shares, middle = recolor.effective_bands(sketch, mask)
    ratios = [recolor.lum(band) / max(1.0, recolor.lum(middle)) for band in bands]
    return mask, ratios


def design(ratios, ratio_span):
    lowest, highest = min(ratios), max(ratios)
    span = max(1e-6, highest - lowest)
    return [(ratio - lowest) / span for ratio in ratios]


def fitted(ratios, t, base_hex, target_ladder):
    """Least squares on (shift, dark, light, lift, chroma, da_dark, da_light, db_dark, db_light)."""
    base_l, base_a, base_b = recolor._srgb_to_lab(base_hex)
    rows_l, rhs_l, rows_ab, rhs_ab = [], [], [], []
    for ratio, ti, target_rgb in zip(ratios, t, target_ladder):
        target_l, target_a, target_b = recolor._srgb_to_lab(tuple(target_rgb))
        dark_side = ratio <= 1.0
        # lift 与 dark 是同一根基向量（(1-ratio) 就是 -(ratio-1)），一起求解会让方程奇异、
        # 解出 shift=140 这种尺度的噪声。lift 交给 widen 阶段处理，这里只解 3 个独立量。
        rows_l.append([1.0, (ratio - 1.0) if dark_side else 0.0, (ratio - 1.0) if not dark_side else 0.0])
        rhs_l.append(target_l - base_l)
        rows_ab.append([base_a, 1.0 - ti, ti, 0.0, 0.0])
        rhs_ab.append(target_a)
        rows_ab.append([base_b, 0.0, 0.0, 1.0 - ti, ti])
        rhs_ab.append(target_b)
    solved_l, *_ = np.linalg.lstsq(np.array(rows_l), np.array(rhs_l), rcond=None)
    solved_ab, *_ = np.linalg.lstsq(np.array(rows_ab), np.array(rhs_ab), rcond=None)
    shift, dark, light = solved_l
    chroma, da_dark, da_light, db_dark, db_light = solved_ab
    return {'dark': max(0.0, round(float(dark), 2)), 'light': max(0.0, round(float(light), 2)),
            'shift': round(float(shift), 2), 'lift': 0.0,
            'chroma': max(0.0, round(float(chroma), 2)),
            'kd': 0.0, 'kl': 0.0,
            'da_dark': round(float(da_dark), 2), 'db_dark': round(float(db_dark), 2),
            'da_light': round(float(da_light), 2), 'db_light': round(float(db_light), 2)}


def ladder(base_hex, knobs):
    colours = recolor.ramp_from_profile(base_hex, RATIOS, knobs=knobs)
    return np.array([recolor._srgb_to_lab(colour) for colour in colours])


def quality(base_hex, target, knobs):
    ramp = ladder(base_hex, knobs)
    diff = target - ramp
    err = float(np.mean(np.sqrt((diff ** 2).sum(axis=1))))
    gaps = [float(np.sqrt(((ramp[i + 1] - ramp[i]) ** 2).sum())) for i in range(len(ramp) - 1)]
    steps = [abs(float(ramp[i + 1][0] - ramp[i][0])) for i in range(len(ramp) - 1)]
    return err, min(gaps), min(steps)


def widen(base_hex, target, knobs):
    """Grow the spans until the ladder reads, spending as little accuracy as possible."""
    best = knobs
    for scale in (1.0, 1.05, 1.1, 1.2, 1.3, 1.45, 1.6, 1.8, 2.0, 2.4, 2.8, 3.2):
        trial = dict(knobs)
        trial['dark'] = round(knobs['dark'] * scale, 2)
        trial['light'] = round(knobs['light'] * scale, 2)
        err, gap, step = quality(base_hex, target, trial)
        if gap >= MIN_DE and step >= MIN_DL:
            return trial, err, gap
        best = trial
    return best, quality(base_hex, target, best)[0], quality(base_hex, target, best)[1]


mask, RATIOS = setup()
SKETCH_SIZE = Image.open(TEXTURES / 'sofa_single.png').size
T = design(RATIOS, RATIOS)
BAND_INDEX = {band: index for index, band in enumerate(
    recolor.effective_bands(Image.open(TEXTURES / 'sofa_single.png').convert('RGBA'), mask)[0])}
pixel = Image.open(TEXTURES / 'sofa_single.png').convert('RGBA').load()
TEXEL_BAND = np.array([BAND_INDEX[pixel[x, y][:3]] for x, y in mask])


def main():
    palettes = recolor.load_palettes()['dye']
    manifest = json.loads(TABLE.read_text(encoding='utf-8'))
    table = {}
    errors = []
    for colour in sofa.COLOURS:
        base = recolor.hex_to_rgb(palettes[colour][len(palettes[colour]) // 2])
        reference = Image.open(REF / f'sofa_single_{colour}.png').convert('RGBA')
        if reference.size != SKETCH_SIZE:
            # 交付图集是 64 px、出货图集是 128 px（见 install_sofa_colors.upscale）：采样前先对齐，
            # 否则 mask 的坐标落在图外，取到的是垃圾值（第一版闭式拟合 shift 140 就是这么来的）。
            reference = reference.resize(SKETCH_SIZE, Image.NEAREST)
        data = reference.load()
        target_bands = [data[x, y][:3] for x, y in mask]
        # 目标阶梯按档取平均（交付图里同一档有笔刷噪声，逐 texel 取首色会被噪点带跑）。
        grouped = {}
        for texel, colour_rgb in zip(mask, target_bands):
            grouped.setdefault(BAND_INDEX[pixel[texel[0], texel[1]][:3]], []).append(colour_rgb)
        target_ladder = []
        for index in range(len(RATIOS)):
            samples = grouped.get(index, [])
            lab = np.array([recolor._srgb_to_lab(rgb) for rgb in samples]) if samples else np.zeros((1, 3))
            averaged = lab.mean(axis=0)
            target_ladder.append(tuple(recolor._lab_to_srgb(tuple(averaged))))
        knobs = fitted(RATIOS, T, base, target_ladder)
        target_lab = np.array([recolor._srgb_to_lab(v) for v in target_ladder])
        knobs, err, gap = widen(base, target_lab, knobs)
        table[colour] = knobs
        errors.append(err)
        print(f'{colour:<11} dE={err:5.2f} gap={gap:4.2f}  {knobs}')
    manifest['fabric'] = table
    TABLE.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8',
                      newline='\n')
    print('mean dE', round(float(np.mean(errors)), 2))


if __name__ == '__main__':
    main()
