#!/usr/bin/env python3
"""Gate: every deviation is reported, and each one is attributed to whoever owns it.

The point of the spec report is not to fail on everything odd - another project's assets may be odd
in ways this tool does not understand. It fails on contradictions (data-defect) and on the tool's own
broken output (tool-bug); it reports undeclared input and unsupported loaders without judging them.
These tests build tiny assets trees and check the class each problem lands in.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import model_spec  # noqa: E402


class SpecTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.assets = self.root / "assets" / "thing"
        (self.assets / "blockstates").mkdir(parents=True)
        (self.assets / "models" / "block").mkdir(parents=True)
        self.artifacts = self.root / "collision"
        self.artifacts.mkdir()

    def state(self, block: str, data: dict):
        (self.assets / "blockstates" / f"{block}.json").write_text(
            json.dumps(data), encoding="utf-8")

    def model(self, name: str, loader: str | None = None):
        body = {"parent": "minecraft:block/block", "elements": []}
        if loader:
            body["loader"] = loader
        (self.assets / "models" / "block" / f"{name}.json").write_text(
            json.dumps(body), encoding="utf-8")

    def artifact(self, block: str, cells: dict):
        (self.artifacts / f"{block}.json").write_text(
            json.dumps({"cells": cells}), encoding="utf-8")

    def check(self):
        return model_spec.findings(self.assets, self.artifacts, mod="thing")

    def test_a_clean_tree_has_nothing_to_say(self):
        self.model("plain")
        self.state("plain", {"variants": {"": {"model": "thing:block/plain"}}})
        self.artifact("plain", {"0,0,0": [[0, 0, 0, 16, 16, 16]]})
        self.assertEqual(self.check(), [])

    def test_a_model_nobody_shipped_is_a_data_defect(self):
        self.state("plain", {"variants": {"": {"model": "thing:block/absent"}}})
        found = self.check()
        self.assertEqual(len(found), 1, found)
        self.assertEqual(found[0]["class"], "data-defect")
        self.assertIn("absent", found[0]["detail"])

    def test_broken_json_is_a_data_defect_not_a_crash(self):
        (self.assets / "blockstates" / "broken.json").write_text("{", encoding="utf-8")
        found = self.check()
        self.assertEqual([item["class"] for item in found], ["data-defect"], found)

    def test_a_blockstate_without_models_is_a_data_defect(self):
        self.state("empty", {"variants": {"": {}}})
        self.assertEqual([item["class"] for item in self.check()], ["data-defect"])

    def test_a_loader_the_icon_pipeline_cannot_read_is_unsupported(self):
        self.model("obj_style")
        self.state("obj_style", {"variants": {"": {"model": "thing:block/obj_style",
                                                   "loader": "neoforge:obj"}}})
        found = self.check()
        self.assertEqual([item["class"] for item in found], ["unsupported"], found)

    def piece(self, name: str, low, high):
        body = {"parent": "minecraft:block/block",
                "elements": [{"from": low, "to": high}]}
        (self.assets / "models" / "block" / f"{name}.json").write_text(
            json.dumps(body), encoding="utf-8")

    def test_cell_slices_without_names_or_a_map_is_undeclared(self):
        # 两份模型都装得进一格，却靠格子属性去挑：工具不知道该把哪一份放哪一格。
        self.piece("slice_a", [0, 0, 0], [8, 8, 8])
        self.piece("slice_b", [8, 0, 0], [16, 8, 8])
        self.state("sliced", {"variants": {
            "column=0,layer=0,row=0": {"model": "thing:block/slice_a"},
            "column=1,layer=0,row=0": {"model": "thing:block/slice_b"}}})
        found = self.check()
        self.assertEqual([item["class"] for item in found], ["undeclared"], found)

    def test_one_whole_piece_drawn_per_cell_needs_no_declaration(self):
        # 整件模型伸出自己的格子：游戏每个格子都画整件，按绝对坐标画才对，偏一格反而是错的。
        self.piece("whole", [0, -4, 0], [16, 30, 16])
        self.state("whole", {"variants": {
            "column=0,layer=0,row=0": {"model": "thing:block/whole"},
            "column=1,layer=0,row=0": {"model": "thing:block/whole"}}})
        self.assertEqual(self.check(), [])

    def test_named_cells_need_no_declaration(self):
        self.model("tile_l0_c0")
        self.state("tile", {"variants": {"column=0,layer=0,row=0": {"model": "thing:block/tile_l0_c0"}}})
        self.assertEqual(self.check(), [])

    def test_a_flat_box_in_an_artefact_is_the_tools_own_bug(self):
        self.model("plate")
        self.state("plate", {"variants": {"": {"model": "thing:block/plate"}}})
        self.artifact("plate", {"0,0,0": [[0, 0, 16, 16, 16, 16]]})
        found = self.check()
        self.assertEqual([item["class"] for item in found], ["tool-bug"], found)
        self.assertIn("apply_collision", found[0]["detail"])

    def test_a_box_outside_the_block_is_also_the_tools_bug(self):
        self.model("plate")
        self.state("plate", {"variants": {"": {"model": "thing:block/plate"}}})
        self.artifact("plate", {"0,0,0": [[0, 0, 0, 16, 17, 16]]})
        self.assertEqual([item["class"] for item in self.check()], ["tool-bug"])

    def test_an_empty_artefact_is_reported_not_called_a_contradiction(self):
        self.model("plate")
        self.state("plate", {"variants": {"": {"model": "thing:block/plate"}}})
        self.artifact("plate", {})
        found = self.check()
        self.assertEqual([item["class"] for item in found], ["unsupported"], found)
        self.assertIn("没有任何盒子", found[0]["detail"])

    def test_only_contradictions_and_our_own_bugs_fail_the_gate(self):
        data = model_spec.report([
            {"class": "data-defect", "block": "a", "detail": "x"},
            {"class": "undeclared", "block": "b", "detail": "y"},
            {"class": "unsupported", "block": "c", "detail": "z"},
            {"class": "tool-bug", "block": "d", "detail": "w"},
        ])
        self.assertEqual(data["counts"], {"data-defect": 1, "undeclared": 1,
                                          "unsupported": 1, "tool-bug": 1})


if __name__ == "__main__":
    unittest.main()
