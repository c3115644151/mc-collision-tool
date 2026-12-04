#!/usr/bin/env python3
"""Gate: both studio pages and their scripts are whole.

The failure this pins: a 48 KB page was rewritten from paged reads, the last ~180 lines (the drag
handlers and boot) were silently dropped, and the page still served -- it just threw "select is not
defined" in the browser. A truncated file that still parses is exactly the kind of damage a line
count catches and a screenshot does not.

Each page now carries `<script src="/<page>.js">`, so the page and its script are checked
separately: either half can be truncated on its own.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "studio" / "static"

PAGES = {
    "collision_tuner": {
        "page": STATIC / "collision_tuner.html",
        "script": STATIC / "studio.js",
        "min_page_lines": 200,
        "min_script_lines": 1200,
        "markers": ("id=\"gl\"", "id=\"stage\"", "class=\"insp\""),
        "functions": ("function main(", "function updateHud(", "async function loadUv(",
                      "function onPointerDown(", "function onPointerMove(", "function addBoxAt("),
    },
    "icon_tuner": {
        "page": STATIC / "icon_tuner.html",
        "script": STATIC / "icon_tuner.js",
        "min_page_lines": 120,
        "min_script_lines": 300,
        "markers": ("id=\"grid\"", "id=\"cells\"", "id=\"big\""),
        "functions": ("function computeFit(", "function visibleItems(", "function thumbUrl(",
                      "function toast("),
    },
}


def parse_check(text: str, label: str, case: unittest.TestCase) -> None:
    for left, right in (("{", "}"), ("(", ")"), ("[", "]")):
        case.assertEqual(text.count(left), text.count(right), f"{label}: unbalanced {left}{right}")


def node_check(text: str, name: str, case: unittest.TestCase) -> None:
    node = shutil.which("node")
    if not node:
        return
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / name
        path.write_text(text, encoding="utf-8")
        done = subprocess.run([node, "--check", str(path)], capture_output=True, text=True)
    case.assertEqual(done.returncode, 0, done.stderr[-400:])


class StudioPageTests(unittest.TestCase):
    def test_pages_load_their_script(self):
        for name, spec in PAGES.items():
            with self.subTest(page=name):
                text = spec["page"].read_text(encoding="utf-8")
                self.assertTrue(text.rstrip().endswith("</html>"), f"{name}: page does not end with </html>")
                tag = f'<script src="/{spec["script"].name}"></script>'
                self.assertEqual(text.count(tag), 1, f"{name}: the page must load exactly one script")

    def test_pages_kept_their_structure(self):
        for name, spec in PAGES.items():
            with self.subTest(page=name):
                text = spec["page"].read_text(encoding="utf-8")
                self.assertGreater(len(text.splitlines()), spec["min_page_lines"],
                                   f"{name}: page shrank to {len(text.splitlines())} lines")
                for marker in spec["markers"]:
                    self.assertIn(marker, text, f"{name}: {marker} is missing")

    def test_scripts_kept_their_size_and_boot_path(self):
        for name, spec in PAGES.items():
            with self.subTest(page=name):
                script = spec["script"].read_text(encoding="utf-8")
                self.assertGreater(len(script.splitlines()), spec["min_script_lines"],
                                   f"{name}: script shrank to {len(script.splitlines())} lines")
                for function in spec["functions"]:
                    self.assertIn(function, script, f"{name}: {function} is missing")

    def test_scripts_parse(self):
        for name, spec in PAGES.items():
            with self.subTest(page=name):
                script = spec["script"].read_text(encoding="utf-8")
                parse_check(script, name, self)
                node_check(script, spec["script"].name, self)


if __name__ == "__main__":
    unittest.main()

