#!/usr/bin/env python3
"""Gate: the batch report says "unsynced" only when it has something to compare against.

Two failure modes this pins: a dynamic shape the dump could not read has no game boxes at all, and
an artifact older than the hand-written shape is not a tuning that failed to land. Both would send
people editing Java that may already be right. Unsynced means: a saved override, on top of the
game's own shape, that still does not match it.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import collision_diff  # noqa: E402


class CollisionDiffTest(unittest.TestCase):
    def test_no_game_reading_means_no_row(self):
        with mock.patch.object(collision_diff, "load_overrides", lambda: {"probe": {"cells": {"0,0,0": [[0, 0, 0, 16, 2, 16]]}}}), \
             mock.patch.object(collision_diff, "arm", lambda name: [name], create=True):
            with mock.patch("collision_tuner.shipped_cells", lambda name, state=None: {"0,0,0": [[0, 0, 0, 16, 8, 16]]}), \
                 mock.patch.object(collision_diff, "game_cells", lambda name, state=None, index=None: {}):
                self.assertEqual(collision_diff.rows(), [])

    def test_no_override_means_nothing_to_report(self):
        with mock.patch.object(collision_diff, "artifact_names", lambda: ["probe"]), \
             mock.patch.object(collision_diff, "load_overrides", lambda: {}), \
             mock.patch.object(collision_diff, "game_cells",
                               lambda name, state=None, index=None: {"0,0,0": [[0, 0, 0, 16, 8, 16]]}):
            self.assertEqual(collision_diff.rows(), [])

    def test_an_override_that_matches_the_game_is_reported_as_clean(self):
        with mock.patch.object(collision_diff, "artifact_names", lambda: ["probe"]), \
             mock.patch.object(collision_diff, "load_overrides",
                               lambda: {"probe": {"cells": {"0,0,0": [[0, 0, 0, 16, 8, 16]]}}}), \
             mock.patch.object(collision_diff, "game_cells",
                               lambda name, state=None, index=None: {"0,0,0": [[0, 0, 0, 16, 8, 16]]}), \
             mock.patch("collision_tuner.shipped_cells", lambda name, state=None: {"0,0,0": [[0, 0, 0, 16, 8, 16]]}), \
             mock.patch("collision_tuner.apply_state",
                       lambda name, cells, state: (dict(cells), {"cells": {"0,0,0": [[0, 0, 0, 16, 8, 16]]}})):
            self.assertEqual(collision_diff.rows(), [])

    def test_a_real_difference_is_reported_with_a_java_target(self):
        base = {"0,0,0": [[0, 0, 0, 16, 8, 16]]}
        over = {"0,0,0": [[0, 0, 0, 16, 4, 16]]}
        with mock.patch.object(collision_diff, "artifact_names", lambda: ["probe"]), \
             mock.patch.object(collision_diff, "load_overrides", lambda: {"probe": {"cells": over}}), \
             mock.patch.object(collision_diff, "game_cells", lambda name, state=None, index=None: dict(base)), \
             mock.patch("collision_tuner.shipped_cells", lambda name, state=None: dict(base)), \
             mock.patch("collision_tuner.apply_state", lambda name, cells, state: (dict(over), {"cells": over})), \
             mock.patch.object(collision_diff, "java_payload",
                               lambda name: {"file": "src/main/java/x/ProbeBlock.java",
                                             "lines": [{"line": 12, "name": "SHAPE"}]}):
            data = collision_diff.rows()
        self.assertEqual(len(data), 1)
        row = data[0]
        self.assertEqual(row["block"], "probe")
        self.assertEqual(row["cells"], 1)
        self.assertEqual(row["file"], "src/main/java/x/ProbeBlock.java")
        self.assertEqual(row["targets"][0]["line"], 12)


if __name__ == "__main__":
    unittest.main()
