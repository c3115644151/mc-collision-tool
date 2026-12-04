#!/usr/bin/env python3
"""Sample the vanilla wood and dye ramps that furniture recolours are mapped onto.

Source of truth: the pinned client jar's own block textures. We never hand-pick these values, so a
piece recoloured to "oak" reads as oak next to vanilla planks instead of as a brown the artist liked.

Each ramp is the texture's opaque pixels sorted by luminance and split into equal-count bands; every
band's colour is that band's mean. Band count is fixed so a 5-band source maps 1:1 onto a 5-band
target, and a piece with 7 painted wood tones gets the target resampled to 7 (see recolor.py).

Usage:
    python -m mcmodel vanilla-palettes [--jar PATH] [--out PATH]
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))


import argparse
import hashlib
import io
import json
import zipfile
from pathlib import Path

from engine import project as project_paths

from PIL import Image

# The table lives next to the code that derives it, so the path holds in a mod checkout
# (<mod>/tools/deploy/) and in the toolkit's own repository alike.
OUT = project_paths.palettes()

WOODS = ("oak", "spruce", "birch", "jungle", "acacia", "dark_oak", "mangrove",
         "cherry", "bamboo", "pale_oak", "crimson", "warped")
DYES = ("white", "orange", "magenta", "light_blue", "yellow", "lime", "pink", "gray",
        "light_gray", "cyan", "purple", "blue", "brown", "green", "red", "black")
BANDS = {"wood": 5, "dye": 4}


def find_jar() -> Path:
    cache = Path.home() / ".gradle/caches/ng_execute"
    for jar in sorted(cache.glob("*/outputs.jar")):
        try:
            with zipfile.ZipFile(jar) as archive:
                if "assets/minecraft/textures/block/oak_planks.png" in archive.namelist():
                    return jar
        except zipfile.BadZipFile:
            continue
    raise SystemExit("no client jar with vanilla block textures under ~/.gradle/caches/ng_execute")


def ramp(archive: zipfile.ZipFile, name: str, bands: int) -> list[str]:
    candidates = (name, name.replace("_carpet", "_wool"))
    for candidate in candidates:
        key = f"assets/minecraft/textures/block/{candidate}.png"
        if key in archive.namelist():
            break
    else:
        raise SystemExit(f"vanilla texture missing: {name}")
    image = Image.open(io.BytesIO(archive.read(key))).convert("RGBA")
    pixels = [p[:3] for p in image.get_flattened_data() if p[3] > 128]
    pixels.sort(key=lambda c: 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2])
    out = []
    for index in range(bands):
        chunk = pixels[index * len(pixels) // bands:(index + 1) * len(pixels) // bands]
        out.append("#%02X%02X%02X" % tuple(round(sum(p[i] for p in chunk) / len(chunk)) for i in range(3)))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jar", type=Path, help="client jar (default: newest one in the gradle cache)")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    jar = args.jar or find_jar()
    with zipfile.ZipFile(jar) as archive:
        data = {
            "source": {
                "jar": jar.name,
                "version": "26.1.2",
                "sha256_12": hashlib.sha256(jar.read_bytes()).hexdigest()[:12],
            },
            "bands": BANDS,
            "wood": {wood: ramp(archive, f"{wood}_planks", BANDS["wood"]) for wood in WOODS},
            "dye": {dye: ramp(archive, f"{dye}_carpet", BANDS["dye"]) for dye in DYES},
        }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{args.out.relative_to(ROOT)}: {len(WOODS)} wood ramps, {len(DYES)} dye ramps, "
          f"source {data['source']['jar']} ({data['source']['sha256_12']})")
    for wood in ("spruce", "oak", "birch", "dark_oak", "acacia", "cherry"):
        print(f"  {wood:9s} {' '.join(data['wood'][wood])}")


if __name__ == "__main__":
    main()
