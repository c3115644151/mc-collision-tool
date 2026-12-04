#!/usr/bin/env python3
"""compress_voxels: the greedy merge must still produce the same boxes.

The merge walks (x, y, z) in a fixed order, takes the longest z-run, then extends in x and y as
far as the run repeats. The implementation now asks an array slice instead of a per-voxel list
test; the walk order, the extension limits and therefore the boxes have to stay identical --
these boxes end up as VoxelShape code, where "almost the same" is a different collision.
"""
from __future__ import annotations

import random
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / "collision"))

from engine.collision.generate import compress_voxels  # noqa: E402


def reference_compress(grid, origin, w, h, d, res):
    """The walk, spelled out voxel by voxel (the shape of the original implementation)."""
    visited = [[[False] * d for _ in range(h)] for __ in range(w)]
    boxes = []
    for x in range(w):
        for y in range(h):
            z = 0
            while z < d:
                if not grid[x][y][z] or visited[x][y][z]:
                    z += 1
                    continue
                z2 = z
                while z2 < d and grid[x][y][z2] and not visited[x][y][z2]:
                    z2 += 1
                x_ext = 0
                while x + x_ext + 1 < w:
                    nx = x + x_ext + 1
                    if any(not grid[nx][y][zz] or visited[nx][y][zz] for zz in range(z, z2)):
                        break
                    x_ext += 1
                y_ext = 0
                while y + y_ext + 1 < h:
                    ny = y + y_ext + 1
                    blocked = False
                    for xx in range(x, x + x_ext + 1):
                        for zz in range(z, z2):
                            if not grid[xx][ny][zz] or visited[xx][ny][zz]:
                                blocked = True
                                break
                        if blocked:
                            break
                    if blocked:
                        break
                    y_ext += 1
                for xx in range(x, x + x_ext + 1):
                    for yy in range(y, y + y_ext + 1):
                        for zz in range(z, z2):
                            visited[xx][yy][zz] = True
                boxes.append(((x + origin[0]) / res, (y + origin[1]) / res, (z + origin[2]) / res,
                              (x + x_ext + 1 + origin[0]) / res, (y + y_ext + 1 + origin[1]) / res,
                              (z2 + origin[2]) / res))
                z = z2
    return boxes


def random_grid(w, h, d, fill, rng):
    return [[[rng.random() < fill for _ in range(d)] for _ in range(h)] for _ in range(w)]


class CompressVoxelsTest(unittest.TestCase):
    def test_matches_the_walk_on_random_grids(self):
        rng = random.Random(20261130)
        for case in range(24):
            w, h, d = (rng.randint(1, 7) for _ in range(3))
            origin = (rng.randint(-4, 4), rng.randint(-4, 4), rng.randint(-4, 4))
            grid = random_grid(w, h, d, rng.choice((0.2, 0.5, 0.8)), rng)
            got = compress_voxels(grid, origin, w, h, d, 16)
            want = reference_compress(grid, origin, w, h, d, 16)
            self.assertEqual(len(got), len(want), f"case {case}: {len(got)} vs {len(want)} boxes")
            for left, right in zip(got, want):
                for axis in range(6):
                    self.assertAlmostEqual(left[axis], right[axis], places=9,
                                           msg=f"case {case}: {left} != {right}")

    def test_single_full_cube_is_one_box(self):
        grid = [[[True] * 4 for _ in range(4)] for _ in range(4)]
        self.assertEqual(compress_voxels(grid, (0, 0, 0), 4, 4, 4, 16), [(0.0, 0.0, 0.0, 0.25, 0.25, 0.25)])

    def test_an_empty_grid_has_no_boxes(self):
        grid = [[[False] * 3 for _ in range(3)] for _ in range(3)]
        self.assertEqual(compress_voxels(grid, (0, 0, 0), 3, 3, 3, 16), [])

    def test_accepts_an_array_without_mutating_the_caller(self):
        import numpy as np
        occ = np.zeros((3, 1, 2), dtype=bool)
        occ[0, 0, :] = True
        before = occ.copy()
        boxes = compress_voxels(occ, (0, 0, 0), 3, 1, 2, 16)
        self.assertEqual(boxes, [(0.0, 0.0, 0.0, 0.0625, 0.0625, 0.125)])
        self.assertTrue(np.array_equal(occ, before), "输入数组被就地改写了")


if __name__ == "__main__":
    unittest.main(verbosity=2)
