#!/usr/bin/env python3
"""Gate: the variant labeller is an interpreter, not a place where one project's words live.

The engine may group states by geometry, but it must not know what a family or a style looks like
in words. These tests feed the interpreter a made-up project (its own words, its own patterns) and
check the rules it claims to support: stack families, ordered parts, pattern mapping, collapse.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import variant_labels  # noqa: E402


class LabellerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "artwork" / "index").mkdir(parents=True)
        variant_labels._CACHE.clear()

    def write(self, blocks: dict):
        path = self.root / "artwork" / "index" / "variant_labels.json"
        path.write_text(json.dumps({"blocks": blocks}, ensure_ascii=False), encoding="utf-8")
        variant_labels._CACHE.clear()

    def test_no_file_is_empty_not_an_error(self):
        self.assertEqual(variant_labels.specs(self.root), {})
        self.assertIsNone(variant_labels.label_for(["k=v"], None))

    def test_stack_families_and_count(self):
        self.write({"thing": {"stack": {
            "family_prop": "stance", "families": {"flat": "FLAT", "up": "UP", "leaning": "UP"},
            "open_suffix": "open", "open_label": "OPENED",
            "count_prop": "many", "count_unit": "units", "single_suffix": "one",
            "label_template": "{family} {count} {unit}", "merge_same_label": True}}})
        spec = variant_labels.spec_for(self.root, "thing")
        self.assertEqual(variant_labels.label_for(["stance=flat_many,many=3", "stance=flat_many,many=3"], spec), "FLAT 3 units")
        self.assertEqual(variant_labels.label_for(["stance=up_one,many=1"], spec), "UP 1 units")
        self.assertEqual(variant_labels.label_for(["stance=up_open,many=1"], spec), "OPENED")
        self.assertTrue(variant_labels.merge_same_label(spec))

    def test_open_forms_stand_in_for_their_family(self):
        # 打开的样子也可能是一族里的一种：模板里写 {family}，家族词由数据决定。
        self.write({"book": {"stack": {
            "family_prop": "stance", "families": {"flat": "FLAT", "wall": "WALL", "open": "FLAT"},
            "open_suffix": "open", "open_template": "OPEN · {family}"}}})
        spec = variant_labels.spec_for(self.root, "book")
        self.assertEqual(variant_labels.label_for(["stance=open"], spec), "OPEN · FLAT")
        self.assertEqual(variant_labels.label_for(["stance=wall_open"], spec), "OPEN · WALL")

    def test_ordered_parts_collapse_and_patterns(self):
        self.write({"pile": {"ordered": {"join": " + ", "merge_same_label": False, "parts": [
            {"prop": "metal", "required": True,
             "labels": {"a": "A", "b": "B", "ab": "AB"}, "order": ["a", "b", "ab"],
             "join": "/", "max_values": 1, "all_label": "EVERY", "many_template": "{n} kinds"},
            {"prop": "shape", "required": True, "patterns": [
                {"regex": "^row_([a-z])$", "template": "row {1}", "upper": True}],
             "join": "/", "max_values": 4},
            {"prop": "stage", "single_template": "step {v}", "range_template": "step {first}-{last}"},
            {"prop": "sealed", "when_value": "true", "label": "sealed"}]}}})
        spec = variant_labels.spec_for(self.root, "pile")
        self.assertEqual(
            variant_labels.label_for(["metal=a,shape=row_a,stage=3"], spec), "A + row A + step 3")
        self.assertEqual(
            variant_labels.label_for(["metal=a,metal=b,metal=ab,shape=row_b,stage=1,stage=9,sealed=true"], spec),
            "EVERY + row B + step 1-9 + sealed")
        self.assertEqual(
            variant_labels.label_for(["metal=a,metal=b,shape=row_a", "x"][0:1] + ["metal=b,shape=row_b"], spec),
            "2 kinds + row A/row B")
        self.assertFalse(variant_labels.merge_same_label(spec))

    def test_a_required_part_that_is_missing_means_no_label(self):
        self.write({"pile": {"ordered": {"parts": [
            {"prop": "metal", "required": True, "labels": {"a": "A"}}]}}})
        spec = variant_labels.spec_for(self.root, "pile")
        self.assertIsNone(variant_labels.label_for(["other=1"], spec))

    def test_unknown_block_gets_no_label(self):
        self.write({"thing": {"stack": {"family_prop": "stance", "families": {"flat": "FLAT"}}}})
        self.assertIsNone(variant_labels.label_for(["stance=flat"], variant_labels.spec_for(self.root, "other")))


if __name__ == "__main__":
    unittest.main()
