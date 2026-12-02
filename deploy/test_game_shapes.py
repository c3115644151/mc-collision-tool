#!/usr/bin/env python3
"""The Java shape reader has to keep agreeing with the classes it reads.

Guards three things: Java's D suffix does not stop the number parser, a switch over LAYER comes
back as one box list per cell, and the shipped shapes stay inside the block they belong to.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import game_shapes  # noqa: E402

FAKE = """
public final class FakeCollisionShapes {
    public static VoxelShape collisionFor(BlockState state) {
        return switch (state.getValue(LAYER)) {
            case 0 -> combine(Block.box(6.0D, 0.0D, 6.0D, 10.0D, 8.0D, 10.0D));
            case 2 -> combine(Block.box(4.0D, 2.5D, 4.0D, 12.0D, 5.0D, 12.0D),
                              Block.box(0.0D, 0.0D, 0.0D, 16.0D, 1.0D, 16.0D));
            default -> Shapes.empty();
        };
    }
}
"""


class GameShapesTest(unittest.TestCase):
    def test_java_double_suffix_is_stripped(self):
        self.assertEqual(game_shapes._normalise("Block.box(6.0D, 0.5f)"), "Block.box(6.0, 0.5)")
        self.assertNotIn("D", game_shapes._normalise("7.25D"))

    def test_switch_cases_become_layers(self):
        layers = game_shapes.layer_boxes(FAKE)
        self.assertEqual([len(layer) for layer in layers], [1, 0, 2])
        self.assertEqual(layers[0][0], [6.0, 0.0, 6.0, 10.0, 8.0, 10.0])
        self.assertEqual(layers[2][1], [0.0, 0.0, 0.0, 16.0, 1.0, 16.0])

    def test_boxes_are_well_formed(self):
        data = game_shapes.collect()
        self.assertGreater(data["stats"]["withShape"], 50, "too few blocks read")
        checked = 0
        for block_id, shape in data["blocks"].items():
            if shape.get("approx") or shape.get("unresolved"):
                continue  # read from literals or not read at all: no shape to promise
            for box in shape["boxes"]:
                for axis in range(3):
                    low, high = box[axis], box[axis + 3]
                    # a limb may be zero-thick on one axis, but never inverted
                    self.assertLessEqual(low, high, block_id)
                    self.assertGreaterEqual(low, -16.0, block_id)
                    self.assertLessEqual(high, 32.0, block_id)
                checked += 1
        self.assertGreater(checked, 100, "almost nothing had a readable shape")

    def test_runtime_variants_are_keyed_by_props_not_order(self):
        """A state key from Java and one from the blockstate json are the same set of pairs."""
        import json
        import tempfile

        dump = {"blocks": {"test:tea_pot": {
            "default": [[3.0, 0.0, 3.0, 13.0, 8.0, 13.0]], "states": 3,
            "variants": {"facing=north,cup_count=0": [[3.0, 0.0, 3.0, 13.0, 8.0, 13.0]],
                         "facing=north,cup_count=1": [[3.0, 0.0, 3.0, 13.0, 8.0, 13.0],
                                                      [0.0, 0.0, 0.0, 2.0, 5.0, 4.0]]}}}}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "shapes_runtime.json"
            path.write_text(json.dumps(dump), encoding="utf-8")
            runtime = game_shapes.from_runtime(path)
        shape = runtime["tea_pot"]
        self.assertEqual(len(shape["variants"]), 2)
        # 顺序不同也必须命中同一变体
        self.assertIn(game_shapes.normalise_state("cup_count=1,facing=north"), shape["variants"])
        self.assertEqual(game_shapes.normalise_state("cup_count=1,facing=north"),
                         game_shapes.normalise_state("facing=north,cup_count=1"))

    @unittest.skipUnless(
        next((game_shapes.project_paths.ROOT / "src/main/java").rglob("CoatRackCollisionShapes.java"), None),
        "coat rack class not in this checkout")
    def test_coat_rack_has_one_layer_per_cell(self):
        shape = game_shapes.shape_for("CoatRackBlock")
        self.assertIsNotNone(shape)
        self.assertEqual([len(layer) for layer in shape["layers"]], [5, 3])


if __name__ == "__main__":
    unittest.main()

class RuntimeTableTests(unittest.TestCase):
    """dump 的 per-state 表：每个状态一行，索引进去重的 shapes 表。"""

    def test_table_form_expands_every_state(self):
        entry = {"shapes": [[[0, 0, 0, 16, 16, 16]], [[1, 0, 1, 2, 16, 2]]],
                 "variants": {"layer=0": 0, "layer=1": 1}}
        variants = game_shapes._variants(entry)
        self.assertEqual(variants["layer=0"], [[0, 0, 0, 16, 16, 16]])
        self.assertEqual(variants["layer=1"], [[1, 0, 1, 2, 16, 2]])

    def test_inline_form_still_reads(self):
        entry = {"variants": {"facing=north": [[0, 0, 0, 1, 1, 1]]}}
        self.assertEqual(game_shapes._variants(entry)["facing=north"], [[0, 0, 0, 1, 1, 1]])

    def test_empty_variant_is_an_answer_not_a_hole(self):
        entry = {"shapes": [[]], "variants": {"open=true": 0}}
        self.assertIn("open=true", game_shapes._variants(entry))

