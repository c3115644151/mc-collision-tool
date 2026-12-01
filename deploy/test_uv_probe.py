#!/usr/bin/env python3
"""Gate: the uv probe keeps pointing at the texture pixels a face really samples.

It used to pin the opposite fact: the wishing well's roof top sampled a pale region, and that pale
region was the asset's own uv (the .bbmodel said the same numbers). The model carried a second,
fully overlapping canopy box whose faces pointed at the texture's scrap area; whichever box drew
first won. The duplicate is gone, so the gate now pins the fixed state: no face of the well may
sample a mostly-white patch. If uv mapping or the asset regresses, this goes red.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import project_paths  # noqa: E402
import uv_probe  # noqa: E402

# 不写死项目名：引擎要能搬去别的模组，门里带项目字面量会被 test_portable_core 拦。
MODEL = f"{project_paths.mod_id()}:block/wishing_well"


class UvProbeTest(unittest.TestCase):
    def test_face_rect_is_inside_the_texture(self):
        report = uv_probe.probe(MODEL)
        self.assertTrue(report["faces"], "no faces were read")
        for row in report["faces"]:
            x0, y0, x1, y1 = row["rect"]
            self.assertLessEqual(x0, x1, row)
            self.assertLessEqual(y0, y1, row)
            self.assertGreaterEqual(x0, 0)
            self.assertGreaterEqual(y0, 0)

    def test_no_well_face_samples_the_textures_scrap_area(self):
        # 顶棚原来有两块完全重合的板，其中一块 uv 指向图集杂物区（58% 白）。删掉重复后，
        # 井上不应该再有任何面采样到 >20% 的白。
        report = uv_probe.probe(MODEL)
        pale = [(row["element"], row["face"], row["share"]) for row in report["pale"]]
        self.assertEqual(pale, [], f"faces sampling white: {pale}")


if __name__ == "__main__":
    unittest.main()
