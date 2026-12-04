#!/usr/bin/env python3
"""Gate: the studio page is still a whole page.

The failure this pins: a 48 KB page was rewritten from paged reads, the last ~180 lines (the drag
handlers and boot) were silently dropped, and the page still served -- it just threw "select is not
defined" in the browser. A truncated HTML that parses as HTML is exactly the kind of damage a byte
count catches and a screenshot does not.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
PAGE = DEPLOY / "collision_tuner.html"


class PageIntegrityTest(unittest.TestCase):
    def setUp(self):
        self.text = PAGE.read_text(encoding="utf-8")
        self.lines = self.text.splitlines()

    def test_page_is_closed_and_has_one_script(self):
        self.assertTrue(self.text.rstrip().endswith("</html>"), "page does not end with </html>")
        self.assertEqual(len(re.findall(r"</script>", self.text)), 1, "script tags are unbalanced")
        self.assertEqual(len(re.findall(r"<script>", self.text)), 1)

    def test_page_kept_its_size(self):
        # 1243 行是补回交互层之后的大小；掉一整段就会明显低于它。
        self.assertGreater(len(self.lines), 1100, f"page shrank to {len(self.lines)} lines")

    def test_the_boot_path_is_present(self):
        for name in ("function main(", "function updateHud(", "async function loadUv(",
                     "function onPointerDown(", "function onPointerMove(", "function addBoxAt("):
            self.assertIn(name, self.text, name + " is missing: the page would load and do nothing")

    def test_script_parses_as_javascript(self):
        body = self.text.split("<script>", 1)[1].rsplit("</script>", 1)[0]
        # 括号配对是便宜的替身：node 不在 CI 的每一步都有，但少一个右括号一定配不上。
        for left, right in (("{", "}"), ("(", ")"), ("[", "]")):
            self.assertEqual(body.count(left), body.count(right), f"unbalanced {left}{right}")

    def test_script_parses_with_node_when_available(self):
        import shutil
        import subprocess
        import tempfile

        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed here")
        body = self.text.split("<script>", 1)[1].rsplit("</script>", 1)[0]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "page.js"
            path.write_text(body, encoding="utf-8")
            done = subprocess.run([node, "--check", str(path)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr[-400:])


if __name__ == "__main__":
    unittest.main()
