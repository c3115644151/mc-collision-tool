#!/usr/bin/env python3
"""calc_air: the vectorised coverage count must equal the per-voxel definition.

The definition is simple and slow: a voxel is covered if any box contains its centre, so the
original implementation tested every voxel against every box. On a ten-cell model that is
minutes of interpreter time. The replacement fills an array slice per box; this test is the
reason it is allowed to exist -- random grids, fractional boxes, boxes that leave the grid, and
the degenerate cases all have to agree with the definition to the last voxel.
"""
from __future__ import annotations

import random
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / "collision"))

from engine.collision.optimize import calc_air  # noqa: E402

RES = 16


def reference_air(grid, origin, w, h, d, res, boxes) -> float:
    """The definition, spelled out voxel by voxel."""
    render_vol = 0
    coll_vol = 0
    for x in range(w):
        for y in range(h):
            for z in range(d):
                mx = (x + origin[0]) / res
                my = (y + origin[1]) / res
                mz = (z + origin[2]) / res
                if grid[x][y][z]:
                    render_vol += 1
                if any(box[0] <= mx < box[3] and box[1] <= my < box[4] and box[2] <= mz < box[5]
                       for box in boxes):
                    coll_vol += 1
    if render_vol == 0:
        return 0.0
    return (coll_vol - render_vol) / render_vol * 100


def random_grid(w, h, d, fill, rng):
    return [[[rng.random() < fill for _ in range(d)] for _ in range(h)] for _ in range(w)]


class CalcAirTest(unittest.TestCase):
    def test_matches_definition_on_random_cases(self):
        rng = random.Random(20261130)
        for case in range(40):
            w, h, d = (rng.randint(1, 6) for _ in range(3))
            origin = (rng.randint(-8, 8), rng.randint(-8, 8), rng.randint(-8, 8))
            grid = random_grid(w, h, d, rng.choice((0.15, 0.5, 0.85)), rng)
            boxes = []
            for _ in range(rng.randint(0, 6)):
                low = [origin[axis] / RES + rng.randint(0, max(1, (w if axis == 0 else h if axis == 1 else d)) * 4) / 4 for axis in range(3)]
                size = [rng.randint(1, 12) / 4 for _ in range(3)]
                boxes.append([low[0], low[1], low[2], low[0] + size[0], low[1] + size[1], low[2] + size[2]])
            got = calc_air(grid, origin, w, h, d, RES, boxes)
            want = reference_air(grid, origin, w, h, d, RES, boxes)
            self.assertAlmostEqual(got, want, places=9, msg=f"case {case}: {got} != {want}")

    def test_box_edges_land_on_the_same_voxels(self):
        # 盒子边界正好落在体素边界上时，"<= low" 与 "< high" 的取舍最容易差一格。
        grid = [[[True] * 4 for _ in range(4)] for _ in range(4)]
        boxes = [[0.0, 0.0, 0.0, 0.25, 1.0, 1.0]]      # 覆盖 x = 0..3 中的 0..3 体素 (1/4 格 = 4 体素)
        self.assertAlmostEqual(calc_air(grid, (0, 0, 0), 4, 4, 4, RES, boxes),
                               reference_air(grid, (0, 0, 0), 4, 4, 4, RES, boxes), places=9)
        half = [[0.0, 0.0, 0.0, 0.125, 1.0, 1.0]]     # 半格 = 2 体素
        self.assertAlmostEqual(calc_air(grid, (0, 0, 0), 4, 4, 4, RES, half),
                               reference_air(grid, (0, 0, 0), 4, 4, 4, RES, half), places=9)

    def test_boxes_outside_the_grid_are_clipped(self):
        rng = random.Random(7)
        grid = random_grid(5, 5, 5, 0.6, rng)
        boxes = [[-4.0, -4.0, -4.0, 4.0, 4.0, 4.0], [0.75, 0.75, 0.75, 9.0, 9.0, 9.0]]
        self.assertAlmostEqual(calc_air(grid, (0, 0, 0), 5, 5, 5, RES, boxes),
                               reference_air(grid, (0, 0, 0), 5, 5, 5, RES, boxes), places=9)

    def test_no_boxes_and_no_geometry(self):
        empty = [[[False] * 2 for _ in range(2)] for _ in range(2)]
        self.assertEqual(calc_air(empty, (0, 0, 0), 2, 2, 2, RES, []), 0.0)
        solid = [[[True] * 2 for _ in range(2)] for _ in range(2)]
        self.assertEqual(calc_air(solid, (0, 0, 0), 2, 2, 2, RES, []), -100.0)

    def test_negative_origin_offsets(self):
        # origin 为负时 low/high 可能是负数：切片起点要夹到 0，不能变成负索引。
        rng = random.Random(11)
        grid = random_grid(6, 4, 5, 0.5, rng)
        origin = (-12, -8, -4)
        boxes = [[-0.5, -0.25, -0.1, 1.5, 1.25, 2.0]]
        self.assertAlmostEqual(calc_air(grid, origin, 6, 4, 5, RES, boxes),
                               reference_air(grid, origin, 6, 4, 5, RES, boxes), places=9)

    def test_large_grid_is_not_slower_than_the_definition_allows(self):
        # 40×40×40 体素、40 个盒子：旧实现是 256 万次内层比较；这里只断言结果正确。
        rng = random.Random(3)
        w = h = d = 40
        grid = random_grid(w, h, d, 0.2, rng)
        boxes = [[rng.randint(0, 30) / 16, rng.randint(0, 30) / 16, rng.randint(0, 30) / 16,
                  rng.randint(31, 40) / 16, rng.randint(31, 40) / 16, rng.randint(31, 40) / 16]
                 for _ in range(40)]
        self.assertAlmostEqual(calc_air(grid, (0, 0, 0), w, h, d, RES, boxes),
                               reference_air(grid, (0, 0, 0), w, h, d, RES, boxes), places=9)


class PlaneThicknessTest(unittest.TestCase):
    """A flat part becomes the thinnest solid box: apply_collision refuses zero thickness."""

    def setUp(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "collision"))
        from engine.collision import optimize
        self.optimize = optimize

    def test_a_plane_on_the_far_edge_grows_inwards(self):
        box = self.optimize.give_planes_thickness([[2.0, 2.0, 16.0, 6.0, 6.0, 16.0]])[0]
        self.assertEqual(box[5], 16.0, "贴边的面必须贴着边界，只向里长")
        self.assertLess(box[5] - box[2], 0.07)
        self.assertGreater(box[5] - box[2], 0.05)

    def test_a_plane_on_the_near_edge_grows_inwards(self):
        box = self.optimize.give_planes_thickness([[0.0, 4.0, 0.0, 0.0, 8.0, 3.0]])[0]
        self.assertEqual(box[0], 0.0)
        self.assertGreater(box[3], 0.05)

    def test_a_plane_inside_grows_both_ways(self):
        box = self.optimize.give_planes_thickness([[7.5, 4.0, 2.0, 7.5, 8.0, 9.0]])[0]
        self.assertLess(box[0], 7.5)
        self.assertGreater(box[3], 7.5)

    def test_an_axis_already_thick_is_left_alone(self):
        source = [1.0, 2.0, 3.0, 5.0, 6.0, 9.0]
        self.assertEqual(self.optimize.give_planes_thickness([source])[0], tuple(source))

    def test_nothing_escapes_the_block(self):
        for box in self.optimize.give_planes_thickness([[-0.5, 0.0, 0.0, 0.0, 16.0, 16.0]]):
            self.assertTrue(all(0.0 <= value <= 16.0 for value in box), box)


if __name__ == "__main__":
    unittest.main(verbosity=2)

