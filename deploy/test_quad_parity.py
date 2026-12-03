#!/usr/bin/env python3
"""The parity comparator itself: a false "match" here would hide a broken renderer."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import quad_parity as qp


def quad(pos, texel, sprite="dwelling_craft:block/x", mirror=False):
    return {"sprite": sprite, "pos": pos, "texel": texel, "mirror": mirror}


class CompareTest(unittest.TestCase):
    def variant(self, quads, state="facing=north"):
        return {"state": state, "quads": quads}

    def test_identical_geometry_passes(self):
        # 同一个 quad 喂给两侧：compartor 必须说 0 问题，否则它对任何输入都不可能是绿的。
        quad_a = quad([[0, 0, 0], [0, 16, 0], [16, 16, 0], [16, 0, 0]],
                      [[0, 0, 0], [0, 16, 0], [16, 16, 0], [16, 0, 0]])
        original = qp.studio_quads
        qp.studio_quads = lambda block, state: [dict(quad_a, _used=False)]
        try:
            result = qp.compare_variant("x", self.variant([quad_a]))
        finally:
            qp.studio_quads = original
        self.assertEqual((result["missing"], result["texel"], result["extra"]), (0, 0, 0))

    def test_vertex_order_is_not_part_of_the_contract(self):
        golden = quad([[0, 0, 0], [0, 16, 0], [16, 16, 0], [16, 0, 0]],
                      [[0, 0, 0], [0, 16, 0], [16, 16, 0], [16, 0, 0]])
        rotated = quad([[16, 16, 0], [16, 0, 0], [0, 0, 0], [0, 16, 0]],
                       [[16, 16, 0], [16, 0, 0], [0, 0, 0], [0, 16, 0]])
        index = qp.match(golden, [rotated])
        self.assertEqual(index, 0, "同一个面换个顶点顺序还是同一个面")

    def test_flipped_texels_are_reported(self):
        golden = quad([[0, 0, 0], [0, 16, 0], [16, 16, 0], [16, 0, 0]],
                      [[0, 0, 0], [0, 16, 0], [16, 16, 0], [16, 0, 0]])
        flipped = quad([[0, 0, 0], [0, 16, 0], [16, 16, 0], [16, 0, 0]],
                       [[0, 16, 0], [0, 0, 0], [16, 0, 0], [16, 16, 0]])
        index = qp.match(golden, [flipped])
        self.assertEqual(index, 0)
        # uv 是逐顶点的：翻过来的 v 必须算错，而不是"同一组 uv 换成别的顶点"
        for vertex in range(4):
            nearest = min(range(4), key=lambda v: qp._dist(flipped["pos"][v], golden["pos"][vertex]))
            self.assertGreater(abs(flipped["texel"][nearest][1] - golden["texel"][vertex][1]), qp.TEXEL_TOLERANCE)

    def test_moved_quad_is_not_the_same_quad(self):
        golden = quad([[0, 0, 0], [0, 16, 0], [16, 16, 0], [16, 0, 0]], [[0, 0, 0]] * 4)
        moved = quad([[0, 0, 2], [0, 16, 2], [16, 16, 2], [16, 0, 2]], [[0, 0, 0]] * 4)
        self.assertIsNone(qp.match(golden, [moved]))


if __name__ == "__main__":
    unittest.main()
