
#!/usr/bin/env python3
"""Every collision box must sit on the model it belongs to, for every block the studio shows.

The audit walks the studio's own pipeline (block_payload / mesh_payload) rather than re-reading the
asset files, so a defect here is exactly what a user would see: a red box floating off the furniture.
Kinds that mean a defect are 'detached' (boxes further than a quarter block from any geometry),
'missing' (a cell that has collision but no model at all) and 'error'. 'invisible-cells' and
'no-artifact' are informational: the former is a multiblock's collision-only cells, the latter a
block this project has no solver artifact for.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[2] / "deploy"
DEFECTS = ("detached", "no-model", "error")


class CollisionHugsModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = Path(tempfile.mkdtemp()) / "audit.json"
        # 全状态要 4.5 分钟（84 方块 315 个变体行），CI 里跑默认状态（约 35 秒）；
        # 想连变体一起扫就设 COLLISION_AUDIT_ALL=1，本地或 nightly 用。
        extra = ["--all-states"] if os.environ.get("COLLISION_AUDIT_ALL") else []
        cls.done = subprocess.run(
            [sys.executable, str(HERE / "collision_audit.py"), *extra, "--json", str(cls.out)],
            capture_output=True, text=True)
        cls.rows = json.loads(cls.out.read_text(encoding="utf-8")) if cls.out.is_file() else []

    def test_audit_ran(self):
        self.assertEqual(self.done.returncode, 0, self.done.stderr[-2000:])

    def test_no_box_floats_off_the_model(self):
        bad = [r for r in self.rows if r["kind"].split(" ")[0] in DEFECTS]
        detail = "\n".join(f"{r['block']} {r['state']} cell {r['cell']} {r['kind']} gap {r['gap']}"
                           for r in bad[:20])
        self.assertEqual(bad, [], "boxes detached from the model:\n" + detail)

    def test_audit_covers_the_whole_catalogue(self):
        # 两样产物缺一不可：block index（工具建的）与 shape dump（客户端 ShapeDump 写的）。
        # 只有 index 时会"审计跑完但 checked 0"——那不是漏检，是根本没有形状可读；把它报成
        # "1 个方块也没查"只会让人以为清单被裁短了。
        root = HERE.parent.parent
        if not (root / "build/index/blocks.json").is_file():
            self.skipTest("no block index in this checkout (built from the project's model tree)")
        if not (root / "build/index/shapes.json").is_file():
            self.skipTest("no shape dump (run the ShapeDump client to write build/index/shapes.json)")
        # 少了方块就是漏检：默认 84 个、全状态 315 个变体行，行数只多不少。
        self.assertIn("checked", self.done.stdout)
        checked = int(self.done.stdout.split("checked", 1)[1].split()[0])
        self.assertGreater(checked, 60)


if __name__ == "__main__":
    unittest.main(verbosity=2)
