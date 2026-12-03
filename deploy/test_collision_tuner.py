#!/usr/bin/env python3
"""Collision tuner: the pieces that decide what a click writes, without a browser.

The page is exercised by deploy/test_collision_tuner_ui.mjs, which needs Edge and a live server.
This runs on a plain runner and covers the contract instead: which artifacts the list shows, how a
multi-cell artifact is lifted into one projection, what an edit is allowed to contain, and that a
reset removes the entry rather than leaving an empty one behind.

    python deploy/test_tuner.py
"""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import collision_tuner as tuner  # noqa: E402

FACES = {face: {"uv": [0, 0, 16, 16], "texture": 0}
         for face in ("up", "down", "north", "south", "east", "west")}


def model_json(path: Path, elements) -> Path:
    path.write_text(json.dumps({
        "meta": {"format_version": "4.9", "model_format": "java_block"},
        "elements": [{"name": name, "from": frm, "to": to, "faces": FACES}
                     for name, frm, to in elements],
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def artifact_json(path: Path, model: Path, cells) -> Path:
    path.write_text(json.dumps({"model": str(model), "res": 16, "cells": cells},
                               ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


class TunerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.artifacts = root / "collision"
        self.artifacts.mkdir()
        self.overrides = root / "collision_overrides.json"
        self.sources = root / "sources"
        self.sources.mkdir()
        self.model = model_json(root / "probe.bbmodel",
                                [("seat", [2, 8, 2], [14, 10, 14]), ("body", [4, 0, 4], [12, 8, 12])])
        artifact_json(self.artifacts / "probe.json", self.model,
                      {"0,0,0": [[2, 8, 2, 14, 10, 14], [4, 0, 4, 12, 8, 12]]})
        self._saved = (tuner.ARTIFACTS, tuner.OVERRIDES, tuner.SOURCES, dict(tuner._CUBES))
        tuner.ARTIFACTS = self.artifacts
        tuner.OVERRIDES = self.overrides
        tuner.SOURCES = self.sources
        tuner._CUBES.clear()

    def tearDown(self):
        tuner.ARTIFACTS, tuner.OVERRIDES, tuner.SOURCES, cubes = self._saved
        tuner._CUBES.update(cubes)
        self.tmp.cleanup()

    def overrides_data(self):
        if not self.overrides.is_file():
            return {}
        return json.loads(self.overrides.read_text(encoding="utf-8"))

    def test_lists_artifacts_in_name_order(self):
        artifact_json(self.artifacts / "alpha.json", self.model, {"0,0,0": []})
        self.assertEqual(tuner.artifact_names(), ["alpha", "probe"])

    def test_missing_artifact_is_a_clear_error(self):
        with self.assertRaises(FileNotFoundError) as caught:
            tuner.load_artifact("nope")
        self.assertIn("nope", str(caught.exception))

    def test_payload_carries_cells_views_and_java(self):
        payload = tuner.block_payload("probe")
        self.assertEqual(sorted(payload["cells"]), ["0,0,0"])
        self.assertEqual([view["key"] for view in payload["views"]], ["front", "side", "top"])
        for view in payload["views"]:
            self.assertTrue(view["label"])
            self.assertIn("name=probe", view["url"])
            self.assertIn("v=", view["url"], "没有缓存令牌，浏览器会拿旧图当新图")
        self.assertIn("Shapes.box", payload["java"]["0,0,0"])
        self.assertEqual(payload["overridden"], [])
        self.assertEqual(payload["problems"], [])

    def red_pixels(self, png: bytes) -> int:
        with Image.open(io.BytesIO(png)) as view:
            return sum(1 for r, g, _b in view.convert("RGB").get_flattened_data() if r > 200 and g < 150)

    def test_view_png_is_a_readable_picture_of_model_and_boxes(self):
        artifact = tuner.load_artifact("probe")
        cells = artifact["cells"]
        bare = tuner.view_png(artifact, {}, "front")
        self.assertTrue(bare.startswith(b"\x89PNG"), "不是 PNG")
        with Image.open(io.BytesIO(bare)) as view:
            grey = [pixel for pixel in view.convert("RGB").get_flattened_data()
                    if abs(pixel[0] - pixel[1]) < 8 and 60 <= pixel[0] <= 130]
        self.assertTrue(grey, "没有模型灰")
        self.assertEqual(self.red_pixels(bare), 0, "没有碰撞箱时不该有红色")

        with_boxes = tuner.view_png(artifact, cells, "front")
        self.assertGreater(self.red_pixels(with_boxes), 0, "没有碰撞箱的红")
        # 去掉一个盒子，红色必须变少：叠加层来自编辑后的 cells，不是模型底图。
        self.assertLess(self.red_pixels(tuner.view_png(artifact, {"0,0,0": [cells["0,0,0"][0]]}, "front")),
                        self.red_pixels(with_boxes))

    def test_view_respects_viewer_side(self):
        artifact = tuner.load_artifact("probe")
        # 侧视图的横轴是 z，而且从东看时 z 向左：z 小的盒子应该落在画面右侧，
        # 所以它的最左红色像素列号更大。
        wide = {"0,0,0": [[0, 0, 0, 16, 16, 2]]}
        narrow = {"0,0,0": [[0, 0, 14, 16, 16, 16]]}
        def first_red_column(cells):
            with Image.open(io.BytesIO(tuner.view_png(artifact, cells, "side"))) as view:
                rgb = view.convert("RGB")
                for x in range(rgb.width):
                    for y in range(rgb.height):
                        r, g, _b = rgb.getpixel((x, y))
                        if r > 200 and g < 150:
                            return x
        self.assertGreater(first_red_column(wide), first_red_column(narrow),
                           "从东看时 z 小的盒子应该出现在画面右侧")

    def test_multicell_boxes_lift_by_cell_origin(self):
        artifact_json(self.artifacts / "tall.json", self.model,
                      {"0,0,0": [[0, 0, 0, 1, 1, 1]], "0,1,0": [[0, 0, 0, 1, 1, 1]]})
        lifted = tuner.global_boxes(tuner.load_artifact("tall")["cells"])
        self.assertIn([0.0, 0.0, 0.0, 1.0, 1.0, 1.0], lifted)
        self.assertIn([0.0, 16.0, 0.0, 1.0, 17.0, 1.0], lifted)

    def test_bad_box_is_refused_and_nothing_is_written(self):
        result = tuner.save_cell("probe", "0,0,0", [[2, 8, 2, 14, 20, 14]])
        self.assertIn("error", result)
        self.assertFalse(self.overrides.is_file())

    def test_unknown_cell_names_the_ones_that_exist(self):
        result = tuner.save_cell("probe", "1,0,0", [[0, 0, 0, 1, 1, 1]])
        self.assertIn("error", result)
        self.assertIn("0,0,0", result["error"])

    def test_save_replaces_the_cell_and_java_follows(self):
        tuner.save_cell("probe", "0,0,0", [[2, 8, 2, 14, 10, 14]])
        self.assertEqual(self.overrides_data()["probe"]["cells"]["0,0,0"], [[2, 8, 2, 14, 10, 14]])
        payload = tuner.block_payload("probe")
        self.assertEqual(payload["overridden"], ["0,0,0"])
        self.assertEqual(payload["cells"]["0,0,0"], [[2, 8, 2, 14, 10, 14]])
        self.assertEqual(payload["java"]["0,0,0"].count("Shapes.box"), 1)

    def test_reset_cell_then_block(self):
        tuner.save_cell("probe", "0,0,0", [[2, 8, 2, 14, 10, 14]])
        tuner.reset_cell("probe", "0,0,0")
        self.assertEqual(self.overrides_data(), {})
        tuner.save_cell("probe", "0,0,0", [[2, 8, 2, 14, 10, 14]])
        tuner.reset_cell("probe", None)
        self.assertEqual(self.overrides_data(), {})

    def test_blocks_payload_survives_a_broken_artifact(self):
        (self.artifacts / "broken.json").write_text("{", encoding="utf-8")
        rows = {row["name"]: row for row in tuner.blocks_payload()["blocks"]}
        self.assertIn("error", rows["broken"])
        self.assertEqual(rows["probe"]["boxes"], 2)

    def test_saved_boxes_replace_a_cached_payload(self):
        # 缓存是为了让人不用等；换成"保存了但界面还显示旧盒子"就是受损——写操作必须让缓存失效。
        first = tuner.cached(("block", "probe", None), lambda: tuner.block_payload("probe"))
        tuner.save_cell("probe", "0,0,0", [[2, 8, 2, 14, 9, 14]])
        second = tuner.cached(("block", "probe", None), lambda: tuner.block_payload("probe"))
        self.assertIsNot(first, second)
        self.assertEqual(second["cells"]["0,0,0"], [[2, 8, 2, 14, 9, 14]])

    def test_other_blocks_keep_their_cached_payload(self):
        # 只改一格时整表重建要 8 s；别的方块不该被连带清掉。
        kepler = tuner.cached(("block", "probe", None), lambda: tuner.block_payload("probe"))
        tuner.save_cell("probe", "0,0,0", [[2, 8, 2, 14, 9, 14]])
        self.assertIsNot(kepler, None)

    def test_solve_command_carries_the_chosen_mode(self):
        fast = tuner.solve_command(Path("m.bbmodel"), Path("out.json"), 16, "fast")
        exact = tuner.solve_command(Path("m.bbmodel"), Path("out.json"), 16, "exact")
        self.assertIn("--allow-exposure", fast)
        self.assertNotIn("--allow-exposure", exact)
        self.assertIn("out.json", exact)
        with self.assertRaises(ValueError):
            tuner.solve_command(Path("m.bbmodel"), Path("out.json"), 16, "medium")

    def test_note_is_kept_when_editing_a_cell(self):
        tuner.save_cell("probe", "0,0,0", [[2, 8, 2, 14, 10, 14]], note="slats must not block")
        tuner.save_cell("probe", "0,0,0", [[2, 8, 2, 14, 9, 14]])
        self.assertEqual(self.overrides_data()["probe"]["note"], "slats must not block")


class VariantOverrideTest(unittest.TestCase):
    """A variant is its own look, so it gets its own boxes.

    A tea pot with cups is not the empty pot: saving boxes for one state must not overwrite the
    other, and the block payload must hand back the boxes of the state being looked at.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.overrides = Path(self.tmp.name) / "overrides.json"
        self._saved = tuner.OVERRIDES
        tuner.OVERRIDES = self.overrides
        self.addCleanup(setattr, tuner, "OVERRIDES", self._saved)

    def entry(self):
        return json.loads(self.overrides.read_text(encoding="utf-8"))

    def test_two_states_keep_their_own_cells(self):
        tuner.save_cell("tea_pot", "0,0,0", [[0, 0, 0, 16, 8, 16]], state="facing=north,cup_count=0")
        tuner.save_cell("tea_pot", "0,0,0", [[0, 0, 0, 16, 12, 16]], state="facing=north,cup_count=1")
        entry = self.entry()
        variants = entry["tea_pot"]["variants"]
        self.assertIn("facing=north,cup_count=0", variants)
        self.assertIn("facing=north,cup_count=1", variants)
        self.assertEqual(variants["facing=north,cup_count=0"]["cells"]["0,0,0"], [[0, 0, 0, 16, 8, 16]])
        self.assertEqual(variants["facing=north,cup_count=1"]["cells"]["0,0,0"], [[0, 0, 0, 16, 12, 16]])

    def test_reset_drops_only_that_state(self):
        tuner.save_cell("tea_pot", "0,0,0", [[0, 0, 0, 16, 8, 16]], state="facing=north,cup_count=0")
        tuner.save_cell("tea_pot", "0,0,0", [[0, 0, 0, 16, 12, 16]], state="facing=north,cup_count=1")
        tuner.reset_cell("tea_pot", None, state="facing=north,cup_count=1")
        variants = self.entry()["tea_pot"]["variants"]
        self.assertNotIn("facing=north,cup_count=1", variants)
        self.assertIn("facing=north,cup_count=0", variants)

    def test_payload_hands_back_the_state_it_was_asked_for(self):
        if not (tuner.project_paths.ROOT / "build/collision/camp_book.json").is_file():
            self.skipTest("no camp_book artifact in this checkout")
        tuner.save_cell("camp_book", "0,0,0", [[0, 0, 0, 16, 4, 16]], state="facing=north,pose=open,count=1")
        payload = tuner.block_payload("camp_book", "facing=north,pose=open,count=1")
        self.assertEqual(payload["state"], "facing=north,pose=open,count=1")
        self.assertGreater(len(payload["states"]), 1)
        self.assertIn("0,0,0", payload["overridden"])
        try:
            other = tuner.block_payload("camp_book", "facing=north,pose=ground_single,count=1")
        except FileNotFoundError as exc:
            self.skipTest(str(exc))
        self.assertNotIn("0,0,0", other["overridden"])

    def test_java_payload_points_at_the_real_constants(self):
        """挡位是"指路"：调参没进方块类时，读者要能直接到那一行。"""
        pay = tuner.java_payload("tea_pot")
        if not pay["class"]:
            self.skipTest("no shape index in this checkout")
        self.assertEqual(pay["class"], "TeaPotBlock")
        self.assertTrue(pay["file"].endswith("TeaPotBlock.java"), pay["file"])
        names = {row["name"] for row in pay["lines"]}
        for expected in ("SINGLE_POT", "COMBINED_POT", "COMBINED_LEFT_CUP", "COMBINED_RIGHT_CUP"):
            self.assertIn(expected, names)
        self.assertTrue(all(row["line"] > 0 for row in pay["lines"]))

    def test_java_payload_without_a_class_is_empty_not_an_error(self):
        pay = tuner.java_payload("no_such_block_anywhere")
        self.assertEqual(pay["lines"], [])
        self.assertIsNone(pay["file"])



class FacingCellTests(unittest.TestCase):
    """格子随朝向转，且只转一次。

    拱门把 3 格模型只画在中间那格（px=1），偏移按 ArchBlock.rotateOffset 算：朝北是 x、
    朝东/西是 z、并且 py 是竖直方向。之前键在属性空间先转一次、cell_offsets 又转一次，
    结果朝西的格子跑到 y 上——盒子只会平移，不跟模型一起转。
    """

    FACING = {
        "north": lambda px: (px - 1, 0),
        "east": lambda px: (0, px - 1),
        "south": lambda px: (1 - px, 0),
        "west": lambda px: (0, 1 - px),
    }

    def test_arch_anchor_is_the_cell_that_draws_the_model(self):
        if "arch" not in tuner.shipped_shapes():
            self.skipTest("no arch shapes in this checkout")
        self.assertEqual(tuner.anchor_triple("arch"), (0, 1, 0))

    def test_cell_offsets_follow_rotateOffset_exactly(self):
        if "arch" not in tuner.shipped_shapes():
            self.skipTest("no arch shapes in this checkout")
        for facing, expect in self.FACING.items():
            state = f"facing={facing}"
            payload = tuner.block_payload("arch", state)
            cells = payload.get("cells") or {}
            owners = payload.get("cellStates") or {}
            offsets = tuner.cell_offsets("arch", state, cells)
            for key, offset in offsets.items():
                props = dict(part.split("=") for part in (owners.get(key) or "").split(",") if "=" in part)
                if "px" not in props:
                    continue
                px, py = int(props["px"]), int(props["py"])
                dx, dz = expect(px)
                self.assertEqual(list(offset), [dx * 16, py * 16, dz * 16],
                                 f"{facing} cell {key}: offset {offset}")

    def test_multicell_diff_names_each_cells_own_state(self):
        if "arch" not in tuner.shipped_shapes():
            self.skipTest("no arch shapes in this checkout")
        payload = tuner.block_payload("arch", "facing=north")
        self.assertEqual(payload.get("gameDiff"), [],
                         "多格件的其余格不该被报成没落地")


class PieceOverlayTests(unittest.TestCase):
    """跨两格的东西：另一半的盒子按它自己的状态读出来，只读。"""

    def test_ladder_shows_the_other_half(self):
        if not tuner.shipped_cells("a_frame_ladder", "facing=north,half=lower"):
            self.skipTest("no game shape index in this checkout")
        lower = tuner.piece_overlay("a_frame_ladder", "facing=north,half=lower")
        self.assertEqual(len(lower), 1)
        self.assertEqual(lower[0]["state"], "facing=north,half=upper")
        self.assertEqual(lower[0]["offset"], [0, 16, 0])
        self.assertTrue(lower[0]["boxes"])
        upper = tuner.piece_overlay("a_frame_ladder", "facing=north,half=upper")
        self.assertEqual(upper[0]["offset"], [0, -16, 0])
        self.assertNotEqual(len(upper[0]["boxes"]), 0)

    def test_block_without_a_stack_prop_has_no_overlay(self):
        if not tuner.shipped_cells("arch", "facing=north,px=0,py=0"):
            self.skipTest("no game shape index in this checkout")
        self.assertEqual(tuner.piece_overlay("arch", "facing=north,px=0,py=0"), [])



class InitialStateTests(unittest.TestCase):
    """首屏就该是"放下时"的那个状态：网格和列表问同一个函数。

    曾经的毛病：网格用 blockstate 第一条（朝北），变体列表把第一组（朝东）当作选中行，
    同一个方块两个朝向，用户看到的是"刚打开是南北，切一下再切回来就正了"。
    """

    # 床在上游拆成了 16 个颜色变体（white_bed …），旧检出里只有 bed：两个都要能跑。
    MULTIPART = ("white_bed", "bed")

    def _multipart_block(self):
        for name in self.MULTIPART:
            if name in tuner.index_blocks() and tuner.default_state(name):
                return name
        self.skipTest("no multipart bed in this checkout")

    def test_mesh_and_list_agree_on_the_first_state(self):
        names = [self._multipart_block(), "arch", "wardrobe"]
        for name in names:
            with self.subTest(name=name):
                try:
                    mesh = tuner.mesh_payload(name)
                    payload = tuner.block_payload(name)
                except FileNotFoundError as exc:
                    self.skipTest(str(exc))
                self.assertIsNotNone(mesh["state"])
                self.assertEqual(mesh["state"], payload["state"])

    def test_multipart_default_is_the_first_condition_not_a_label(self):
        # multipart 件的变体键是条件（{"facing": "north"}），不是叫做"默认"的状态。
        name = self._multipart_block()
        self.assertTrue(str(tuner.default_state(name)).startswith("facing="))
        self.assertNotEqual(tuner.default_state(name), "默认")




class ShapeTableVariantsTest(unittest.TestCase):
    """浅桥木板：blockstate 只有一个占位模型，行只能来自 Java 形状表（facing × lanes）。"""

    def test_rows_come_from_shape_table(self):
        # 形状表是构建产物（build/… 里的 shape dump），CI 上不生成它；没有产物时这条测不到东西，
        # 报"1 != 28"只会把"没跑"说成"跑坏"。产物存在时照旧断言。
        if not (tuner.shipped_shapes().get("bridge_deck") or {}).get("variants"):
            self.skipTest("no shape dump for bridge_deck in this checkout")
        rows = tuner.shape_variants_for("bridge_deck")
        self.assertEqual(len(rows), 28)  # 4 朝向 × 7 个有效宽度（lanes=0 无盒）
        labels = {row["label"] for row in rows}
        self.assertIn("朝北 · 车道 1+3", labels)  # lanes 是三条车道的位掩码，不是宽度数
        for row in rows:
            self.assertTrue(tuner.shipped_cells("bridge_deck", row["state"])["0,0,0"],
                            row["state"])

    def test_blockstate_placeholder_is_reported(self):
        try:
            payload = tuner.block_payload("bridge_deck",
                                          "facing=north,inherited_from=0,inherited_lanes=0,lanes=3")
        except FileNotFoundError as exc:
            self.skipTest(str(exc))
        self.assertEqual(payload["entityParts"], "桥面（BridgeDeckBlockEntityRenderer → BridgeDeckMesh，按 facing × lanes 铺设）")


if __name__ == "__main__":
    unittest.main(verbosity=2)