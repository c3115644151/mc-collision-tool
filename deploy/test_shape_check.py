#!/usr/bin/env python3
"""Gate: the shape/model comparison is one-sided, and a shape inside the model is never a finding.

Reaching outside the drawn geometry puts a hitbox where nothing is painted; a shape smaller than the
model is normal (a low box that hugs the floor). The pure part of shape_check is worth pinning without a dump.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import shape_check  # noqa: E402


class OutsideTest(unittest.TestCase):
    def test_a_box_inside_the_model_is_silent(self):
        self.assertEqual(shape_check.outside([[2, 0, 2, 4, 8, 4]], [0, 0, 0, 16, 16, 16]), 0.0)

    def test_a_shape_reaching_past_the_model_reports_the_distance(self):
        self.assertAlmostEqual(shape_check.outside([[0, 0, 0, 16, 20, 16]], [0, 0, 0, 16, 16, 16]), 4.0)

    def test_tolerance_absorbs_a_sliver(self):
        boxes = [[0, 0, 0, 16, 16.5, 16]]
        bbox = [0, 0, 0, 16, 16, 16]
        self.assertLess(shape_check.outside(boxes, bbox), shape_check.TOLERANCE)

    def test_negative_coordinates_count_too(self):
        self.assertAlmostEqual(shape_check.outside([[-2, 0, 0, 16, 16, 16]], [0, 0, 0, 16, 16, 16]), 2.0)


if __name__ == "__main__":
    unittest.main()
