#!/usr/bin/env python3
"""Assert the tuned recolour engine is actually present in this checkout.

Why this exists: the profile engine (recolor.recolor_by_profile + recolor_engine + the shading and
override tables) once lived only on a feature branch. Rebuilding that branch on top of main dropped
every file main did not have, and the pipeline silently fell back to the 1:1 band swap: the shipped
sofa/bed/parasol atlases were no longer reproducible and nothing failed. A library that a generator
imports must be asserted by name, not assumed from a successful run.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

DEPLOY = Path(__file__).resolve().parent
sys.path.insert(0, str(DEPLOY))

import recolor  # noqa: E402
import recolor_engine  # noqa: E402

failures: list[str] = []


def check(ok: bool, message: str) -> None:
    if not ok:
        failures.append(message)


for name in ('recolor_by_profile', 'shading_for', 'slot_bands', 'luminance_profile',
             'ramp_from_base', 'ramp_from_profile', 'effective_bands', 'ladder_ratios'):
    check(hasattr(recolor, name), f'recolor.{name} is missing: the 1:1 variant() path is not the tuned engine')
for name in ('build_mask', 'decode', 'slot_of', 'element_size'):
    check(hasattr(recolor_engine, name), f'recolor_engine.{name} is missing')

for table in ('palette_shading.json', 'recolor_overrides.json'):
    path = DEPLOY / table
    check(path.is_file(), f'{table} is missing')
    if path.is_file():
        try:
            json.loads(path.read_text(encoding='utf-8'))
            check(True, '')
        except json.JSONDecodeError as error:
            check(False, f'{table} does not parse: {error}')

# 沙发与遮阳伞是"画稿 + 遮罩"的换色家族，必须走 profile 引擎；床是美术 16 色逐张交付，
# 安装器只做导入与换名，所以它要守的是"读的是交付件"，不是"调了换色函数"。
for name in ('install_sofa_colors.py', 'install_parasol_colors.py'):
    path = DEPLOY / name
    check(path.is_file(), f'{name} is missing: that family has no generator left')
    if path.is_file():
        text = path.read_text(encoding='utf-8')
        check('recolor_by_profile' in text or 'recolour_by_profile' in text,
              f'{name} does not call recolor_by_profile; it is not on the tuned path')

bed = DEPLOY / 'install_bed_colors.py'
check(bed.is_file(), 'install_bed_colors.py is missing: the bed family has no generator left')
if bed.is_file():
    check('artwork/deliveries/beds' in bed.read_text(encoding='utf-8'),
          'install_bed_colors.py no longer reads the artist deliveries')

if failures:
    print('recolour engine is incomplete:')
    for failure in failures:
        print('  - ' + failure)
    raise SystemExit(1)
print('recolour engine present: profile API, shading tables and three installers')