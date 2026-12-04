#!/usr/bin/env python3
"""Rendering must not drift: every block state's quads are frozen against the game.

The freeze was taken when the live parity run reported 695 of 695 geometries identical to the
quads Minecraft baked, so a change here means the viewport stopped drawing what the game draws.
Regenerating is a decision: run the client dump, get parity back to 695/695, then re-freeze with
    python -m mcmodel quad-parity --write-reference deploy/fixtures/quads_reference.json --from-studio
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import quad_parity


class ReferenceTest(unittest.TestCase):
    def test_every_frozen_state_still_draws_the_same_quads(self):
        from engine import project as project_paths
        path = Path(getattr(project_paths, "ROOT", Path.cwd())) / "artwork/index/quads_parity_reference.json"
        if not path.is_file():
            self.skipTest("quads_reference.json not in this checkout")
        report = quad_parity.compare_reference(path)
        self.assertGreater(report["checked"], 600, "参考文件应当是整份，不是几条样例")
        drifted = report["drifted"][:5]
        self.assertFalse(drifted, "渲染漂移：" + ", ".join(
            f"{item['block']} {item['state']} ({item['wantCount']}→{item['gotCount']})" for item in drifted))


if __name__ == "__main__":
    unittest.main()
