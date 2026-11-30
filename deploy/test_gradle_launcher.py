#!/usr/bin/env python3
"""`mcmodel` has to reach Gradle even when the wrapper's lock file is stuck.

A leftover `gradle-<v>-bin.zip.lck` makes `gradlew.bat` die with "access denied" before it starts,
while the unpacked distribution sitting next to it works. These tests pin the two decisions that
fallback needs: read the version from the wrapper's own properties, and only accept a distribution
that is actually unpacked.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from mcmodel.cli import gradle_version, unpacked_gradle  # noqa: E402

BINARY = "gradle.bat" if sys.platform == "win32" else "gradle"


class GradleLauncherTest(unittest.TestCase):
    def make_root(self, version: str = "9.2.1") -> Path:
        root = Path(self.tmp.name)
        (root / "gradle" / "wrapper").mkdir(parents=True)
        (root / "gradle" / "wrapper" / "gradle-wrapper.properties").write_text(
            "distributionBase=GRADLE_USER_HOME\n"
            f"distributionUrl=https\\://services.gradle.org/distributions/gradle-{version}-bin.zip\n",
            encoding="utf-8")
        return root

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dists = Path(self.tmp.name) / "dists"

    def tearDown(self):
        self.tmp.cleanup()

    def unpack(self, version: str, binary: str = BINARY) -> Path:
        path = self.dists / f"gradle-{version}-abc123" / f"gradle-{version}" / "bin" / binary
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
        return path

    def test_version_comes_from_the_wrapper_properties(self):
        root = self.make_root("9.2.1")
        self.assertEqual(gradle_version(root), "9.2.1")

    def test_missing_properties_means_no_version(self):
        self.assertIsNone(gradle_version(Path(self.tmp.name)))

    def test_finds_the_unpacked_distribution(self):
        root = self.make_root("9.2.1")
        expected = self.unpack("9.2.1")
        self.assertEqual(unpacked_gradle(root, self.dists), expected)

    def test_ignores_a_distribution_for_another_version(self):
        root = self.make_root("9.2.1")
        self.unpack("8.10")
        self.assertIsNone(unpacked_gradle(root, self.dists))

    def test_ignores_a_distribution_that_was_never_unpacked(self):
        root = self.make_root("9.2.1")
        (self.dists / "gradle-9.2.1-abc123").mkdir(parents=True)
        self.assertIsNone(unpacked_gradle(root, self.dists))


if __name__ == "__main__":
    unittest.main(verbosity=2)
