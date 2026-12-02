#!/usr/bin/env python3
"""Compare Blockbench's own orthographic top view with our offline renderer's top view.

Both draw the same four canopy planes, so both must agree on the silhouette (which pixels
the model covers) and on the pattern inside it (cloth versus pale lining). Any disagreement
is a pipeline defect: either the uv mapping, the per-face rotation, or the alpha handling.
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]


def crop_to_content(image: Image.Image, background) -> Image.Image:
    array = np.array(image.convert('RGB')).astype(int)
    mask = (np.abs(array - np.array(background)).sum(axis=2) > 12)
    rows = np.where(mask.any(axis=1))[0]
    columns = np.where(mask.any(axis=0))[0]
    if rows.size == 0 or columns.size == 0:
        raise SystemExit('empty image: ' + 'no content found')
    return image.crop((columns[0], rows[0], columns[-1] + 1, rows[-1] + 1))


def classes(image: Image.Image, cloth, lining) -> np.ndarray:
    array = np.array(image.convert('RGB')).astype(float)
    cloth_distance = np.linalg.norm(array - np.array(cloth, dtype=float), axis=2)
    lining_distance = np.linalg.norm(array - np.array(lining, dtype=float), axis=2)
    return cloth_distance <= lining_distance


def report(native_path: Path, ours_path: Path, background) -> int:
    native = crop_to_content(Image.open(native_path), background)
    ours = crop_to_content(Image.open(ours_path), background)
    ours = ours.resize(native.size, Image.NEAREST)
    native_array = np.array(native.convert('RGB')).astype(float)
    ours_array = np.array(ours.convert('RGB')).astype(float)
    # Cloth and lining colours come from the two images themselves: the most saturated pixel
    # of each side is the cloth, the palest opaque pixel is the lining.
    cloth = ours_array.reshape(-1, 3)[np.abs(ours_array.reshape(-1, 3).max(axis=1)
                                              - ours_array.reshape(-1, 3).min(axis=1)).argmax()]
    lining = ours_array.reshape(-1, 3)[ours_array.reshape(-1, 3).sum(axis=1).argmax()]
    native_classes = classes(native, cloth, lining)
    ours_classes = classes(ours, cloth, lining)
    disagree = int((native_classes ^ ours_classes).sum())
    total = native_classes.size
    print(f'native {native.size}  ours {ours.size}')
    print(f'cloth/lining classification disagreements: {disagree} px of {total} ({disagree / total:.2%})')
    common = ours_classes
    print(f'cloth share native {native_classes.mean():.3f}  ours {ours_classes.mean():.3f}')
    return disagree


if __name__ == '__main__':
    background = (0, 0, 0) if 'bb' in sys.argv[1] else (32, 34, 40)
    raise SystemExit(1 if report(Path(sys.argv[1]), Path(sys.argv[2]), background) > 0 else 0)
