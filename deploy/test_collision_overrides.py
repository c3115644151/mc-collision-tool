#!/usr/bin/env python3
"""Gate: a collision override replaces a cell wholesale, and a bad override fails loudly.

The override layer exists so a person can correct one cell without re-running a solver that
takes minutes. That only works if the file is authoritative and readable back: an override that
names a cell the artifact does not have, or a box outside the block, must be an error at this
gate rather than a shape the game silently disagrees with.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import apply_collision  # noqa: E402

ARTIFACT = {"model": "probe", "res": 16, "cells": {"0,0,0": [[4, 0, 4, 12, 16, 12]]}}


class CollisionOverrideTests(unittest.TestCase):
    def test_no_override_returns_the_artifact(self):
        cells, problems = apply_collision.resolve(ARTIFACT, "probe", {})
        self.assertEqual(problems, [])
        self.assertEqual(cells["0,0,0"], [[4, 0, 4, 12, 16, 12]])

    def test_override_replaces_the_whole_cell(self):
        overrides = {"probe": {"cells": {"0,0,0": [[4, 0, 4, 12, 8, 12]]}}}
        cells, problems = apply_collision.resolve(ARTIFACT, "probe", overrides)
        self.assertEqual(problems, [])
        self.assertEqual(cells["0,0,0"], [[4, 0, 4, 12, 8, 12]])

    def test_override_for_a_missing_cell_is_an_error(self):
        overrides = {"probe": {"cells": {"9,9,9": [[4, 0, 4, 12, 8, 12]]}}}
        _, problems = apply_collision.resolve(ARTIFACT, "probe", overrides)
        self.assertTrue(problems)
        self.assertIn("9,9,9", problems[0])

    def test_box_outside_the_block_is_an_error(self):
        overrides = {"probe": {"cells": {"0,0,0": [[4, 0, 4, 12, 20, 12]]}}}
        _, problems = apply_collision.resolve(ARTIFACT, "probe", overrides)
        self.assertTrue(problems)
        self.assertIn("axis 1", problems[0])

    def test_inverted_box_is_an_error(self):
        overrides = {"probe": {"cells": {"0,0,0": [[12, 0, 4, 4, 16, 12]]}}}
        _, problems = apply_collision.resolve(ARTIFACT, "probe", overrides)
        self.assertTrue(problems)
        self.assertIn("axis 0", problems[0])

    def test_java_of_an_overridden_cell_follows_the_override(self):
        overrides = {"probe": {"cells": {"0,0,0": [[4, 0, 4, 12, 8, 12]]}}}
        cells, _ = apply_collision.resolve(ARTIFACT, "probe", overrides)
        java = apply_collision.to_java(cells["0,0,0"])
        self.assertIn("0.5000", java)
        self.assertIn("0.2500, 0.0000, 0.2500, 0.7500, 0.5000, 0.7500", java)


class OverrideFileTests(unittest.TestCase):
    def test_missing_file_means_no_overrides(self):
        missing = Path(tempfile.gettempdir()) / "collision_overrides_does_not_exist.json"
        self.assertEqual(apply_collision.load_overrides(missing), {})

    def test_non_object_file_is_rejected(self):
        directory = Path(tempfile.mkdtemp(prefix="collision-overrides-"))
        self.addCleanup(shutil.rmtree, directory, True)
        path = directory / "overrides.json"
        path.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
        with self.assertRaises(SystemExit):
            apply_collision.load_overrides(path)


if __name__ == "__main__":
    unittest.main()
