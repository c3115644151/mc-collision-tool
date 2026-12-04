#!/usr/bin/env python3
"""Gate: the studio page and its script are both whole.

The failure this pins: a 48 KB page was rewritten from paged reads, the last ~180 lines (the drag
handlers and boot) were silently dropped, and the page still served -- it just threw "select is not
defined" in the browser. A truncated file that still parses is exactly the kind of damage a byte
count catches and a screenshot does not.

The script now lives in `studio.js` (the page carries `<script src="/studio.js">`); the two halves
are checked separately because each can be truncated on its own.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
PAGE = DEPLOY / "collision_tuner.html"
SCRIPT = DEPLOY / "studio.js"


class PageIntegrityTest(unittest.TestCase):
    def setUp(self):
        self.text = PAGE.read_text(encoding="utf-8")
        self.lines = self.text.splitlines()
        self.script = SCRIPT.read_text(encoding="utf-8")

    def test_page_is_closed_and_loads_the_script(self):
        self.assertTrue(self.text.rstrip().endswith("</html>"), "page does not end with </html>")
        self.assertEqual(self.text.count('<script src="/studio.js"></script>'), 1,
                         "the page must load exactly one studio script")

    def test_page_kept_its_structure(self):
        self.assertGreater(len(self.lines), 200, f"page shrank to {len(self.lines)} lines")
        for marker in ("id=\"gl\"", "id=\"stage\"", "class=\"insp\""):
            self.assertIn(marker, self.text, marker + " is missing: the page cannot draw")

    def test_the_boot_path_is_in_the_script(self):
        for name in ("function main(", "function updateHud(", "async function loadUv(",
                     "function onPointerDown(", "function onPointerMove(", "function addBoxAt("):
            self.assertIn(name, self.script, name + " is missing: the page would load and do nothing")

    def test_script_kept_its_size(self):
        self.assertGreater(len(self.script.splitlines()), 1200,
                           f"script shrank to {len(self.script.splitlines())} lines")

    def test_script_parses_as_javascript(self):
        # 括号配对是便宜的替身：node 不在 CI 的每一步都有，但少一个右括号一定配不上。
        for left, right in (("{", "}"), ("(", ")"), ("[", "]")):
            self.assertEqual(self.script.count(left), self.script.count(right), f"unbalanced {left}{right}")

    def test_script_parses_with_node_when_available(self):
        import shutil
        import subprocess
        import tempfile

        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed here")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "studio.js"
            path.write_text(self.script, encoding="utf-8")
            done = subprocess.run([node, "--check", str(path)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr[-400:])


if __name__ == "__main__":
    unittest.main()
