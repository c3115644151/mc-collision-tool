#!/usr/bin/env python3
"""Gate: this project's variant wording is what the data file says, and it does not repeat itself.

The engine only interprets artwork/index/variant_labels.json, so these assertions are about our
content: a stack is named by how it stands and how many it holds, several mechanics that share one
block stay one row per look, and a look that two models render the same is not listed twice.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

DEPLOY = Path(__file__).resolve().parent
sys.path.insert(0, str(DEPLOY))

import collision_tuner as tuner  # noqa: E402
import variant_labels  # noqa: E402

ROOT = tuner.ROOT
DATA = variant_labels.path_for(ROOT)


def needs_project_data(cls):
    """A tools-only checkout has no artwork/ tree: report that, do not pretend the data is wrong."""
    if not DATA.is_file():
        raise unittest.SkipTest("no artwork/index/variant_labels.json in this checkout")
    return cls


class StackNamingTest(unittest.TestCase):
    """Books: the block class rotates wall/floor/upright differently, so the list keeps them apart."""

    def test_every_stance_keeps_its_own_row(self):
        labels = [v["label"] for v in tuner.shape_variants_for("camp_book")]
        spec = variant_labels.spec_for(ROOT, "camp_book")
        families = spec["stack"]["families"]
        self.assertFalse(variant_labels.merge_same_label(spec), "并组会抹掉方块类自己区分的东西")
        self.assertEqual(len(labels), 14, labels)
        for word in (families["ground"], families["upright"], families["wall"]):
            self.assertEqual(len([l for l in labels if l.startswith(word)]), 4, (word, labels))

    def test_open_books_name_the_stance_they_were_placed_in(self):
        spec = variant_labels.spec_for(ROOT, "camp_book")
        opens = [v["label"] for v in tuner.shape_variants_for("camp_book")
                 if v["label"].startswith("摊开")]
        self.assertEqual(len(opens), 2, opens)   # 横着摊开一份模型，竖着/贴墙共用另一份
        self.assertTrue(any(spec["stack"]["families"]["ground"] in label for label in opens), opens)

    def test_merged_row_still_points_at_a_real_state(self):
        for variant in tuner.shape_variants_for("camp_book"):
            self.assertIn(variant["state"], variant["states"], variant["label"])


class SharedBlockNamingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        needs_project_data(cls)
    """One block placed by several items: the row says which items, the looks stay distinct rows."""

    def test_coin_looks_are_numbered_not_merged(self):
        spec = variant_labels.spec_for(ROOT, "coin_pile")
        self.assertFalse(variant_labels.merge_same_label(spec))
        labels = [v["label"] for v in tuner.shape_variants_for("coin_pile")]
        self.assertEqual(len(labels), len(set(labels)), "标签重名却当成了不同变体")

    def test_a_look_reads_as_metal_style_stage(self):
        spec = variant_labels.spec_for(ROOT, "coin_pile")
        group = next(v for v in tuner.shape_variants_for("coin_pile")
                     if "composition=gold" in v["state"] and "stage=0" in v["state"])
        label = variant_labels.label_for(group["states"], spec)
        self.assertIsNotNone(label, group["label"])
        self.assertIn(spec["ordered"]["parts"][0]["labels"]["gold"], label, label)


if __name__ == "__main__":
    unittest.main()

