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


    def test_a_variant_override_only_touches_its_own_state(self):
        """Two states of one block get their own boxes; the block-wide entry stays the default."""
        overrides = {"probe": {
            "cells": {"0,0,0": [[0, 0, 0, 16, 8, 16]]},
            "variants": {"facing=north,cup_count=1": {"cells": {"0,0,0": [[0, 0, 0, 16, 12, 16]]}},
                         "facing=north,cup_count=2": {"cells": {"0,0,0": [[0, 0, 0, 16, 3, 16]]}}}}}
        base, _ = apply_collision.resolve(ARTIFACT, "probe", overrides)
        one, _ = apply_collision.resolve(ARTIFACT, "probe", overrides, "facing=north,cup_count=1")
        two, _ = apply_collision.resolve(ARTIFACT, "probe", overrides, "facing=north,cup_count=2")
        self.assertEqual(base["0,0,0"][0][4], 8)
        self.assertEqual(one["0,0,0"][0][4], 12)
        self.assertEqual(two["0,0,0"][0][4], 3)
        self.assertEqual(apply_collision.variant_states(overrides, "probe"),
                         ["facing=north,cup_count=1", "facing=north,cup_count=2"])


    def test_diff_game_names_the_cells_that_disagree(self):
        """--diff-game exists so a tuning nobody pasted into the block class is visible."""
        cells = {"0,0,0": [[0, 0, 0, 16, 8, 16]]}
        same = {"0,0,0": [[0, 0, 0, 16, 8, 16]]}
        other = {"0,0,0": [[0, 0, 0, 16, 4, 16]]}
        self.assertEqual(apply_collision.diff_game(cells, same), [])
        lines = apply_collision.diff_game(cells, other, "facing=north")
        self.assertEqual(len(lines), 1)
        self.assertIn("facing=north cell 0,0,0", lines[0])
        self.assertIn("tuned 1 box, game 1 box", lines[0])
        self.assertEqual(len(apply_collision.diff_game(cells, {"0,1,0": [[0, 0, 0, 16, 1, 16]]})), 2)

    def test_an_unreadable_game_shape_is_unknown_not_unsynced(self):
        """dump 读不到盒子（动态形状）不等于调参没落地，不能报成未同步。"""
        cells = {"0,0,0": [[0, 0, 0, 16, 8, 16]]}
        self.assertEqual(apply_collision.diff_game(cells, {}), [])

    def test_game_cells_reads_layers_as_cells(self):
        import json
        import tempfile

        index = {"blocks": {"probe": {"layers": [[[0, 0, 0, 16, 8, 16]], [[0, 0, 0, 16, 4, 16]]],
                                      "boxes": [[0, 0, 0, 16, 8, 16]]}}}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "shapes.json"
            path.write_text(json.dumps(index), encoding="utf-8")
            cells = apply_collision.game_cells("probe", None, path)
        self.assertEqual(sorted(cells), ["0,0,0", "0,1,0"])
        self.assertEqual(cells["0,1,0"][0][4], 4)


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