import json
import tempfile
import unittest
from pathlib import Path

from item_icon_proxy import (
    GUI_FLOOR_Y,
    GUI_ICON_TARGET_PX,
    VANILLA_BLOCK_GUI,
    gui_icon_target_px,
    collect_model_ids,
    fit_gui_projection,
    geometry_bounds,
    normalize_to_block,
    replace_gui_case_model_ids,
    rotate_relative_to_vanilla_gui,
    unwrap_generated_gui_select,
    wrap_gui_only,
)


class ItemIconProxyTests(unittest.TestCase):
    ROOT = Path(__file__).resolve().parents[2]
    ASSETS = ROOT / "src/main/resources/assets/dwelling_craft"

    def test_water_barrel_icon_uses_lidded_source_not_open_barrel(self):
        # The GUI icon shows a closed barrel: the open variant is only used in
        # world/blockstate for the fluid states. Using the open source in the icon
        # proxy drops the lid and makes the slot look like an empty broken barrel.
        proxy = json.loads((self.ASSETS / "models/item_icons/water_barrel/variant_0.json").read_text(encoding="utf-8"))
        self.assertEqual(proxy["parent"], "dwelling_craft:block/water_barrel")
        lidded = json.loads((self.ASSETS / "models/block/water_barrel.json").read_text(encoding="utf-8"))
        opened = json.loads((self.ASSETS / "models/block/water_barrel_open.json").read_text(encoding="utf-8"))
        self.assertGreater(len(lidded["elements"]), len(opened["elements"]))

    def test_one_block_model_keeps_authored_scale_and_uses_vanilla_gui(self):
        model = {"elements": [{"from": [0, 0, 0], "to": [16, 16, 16]}]}
        result = normalize_to_block(model)
        self.assertEqual(result["scale"], 1.0)
        self.assertEqual(result["final_bounds"], (0.0, 0.0, 0.0, 16.0, 16.0, 16.0))
        self.assertEqual(result["model"]["display"]["gui"], VANILLA_BLOCK_GUI)

    def test_authored_gui_display_is_discarded_for_the_vanilla_camera(self):
        """A bbmodel's own GUI camera must never reach the generated proxy.

        Authored values in the sources used a 45 degree yaw (the model's back face)
        and translations up to a third of a slot, so the normalizer overrides them.
        """
        model = {
            "elements": [{"from": [0, 0, 0], "to": [16, 16, 16]}],
            "display": {"gui": {"rotation": [30, -135, 0], "translation": [0, 2.5, 0],
                                "scale": [0.3, 0.3, 0.3]}},
        }
        result = normalize_to_block(model)
        self.assertEqual(result["model"]["display"]["gui"], VANILLA_BLOCK_GUI)
        self.assertEqual(result["gui_scale"], [0.625, 0.625, 0.625])

    def test_small_objects_grow_to_block_size_and_rest_on_floor(self):
        model = {"elements": [{"from": [30, 10, 5], "to": [34, 14, 9]}]}
        result = normalize_to_block(model)
        self.assertEqual(result["scale"], 4.0)
        self.assertEqual(result["final_bounds"], (0.0, 0.0, 0.0, 16.0, 16.0, 16.0))

    def test_multiblock_geometry_shrinks_into_one_block(self):
        model = {"elements": [{"from": [-16, 0, 0], "to": [16, 12, 8]}]}
        result = normalize_to_block(model)
        self.assertAlmostEqual(result["scale"], 0.5)
        # normalize_to_block centers all three axes on the block centre so a
        # flat icon does not sit low in the slot; this unit checks the AABB fit.
        self.assertEqual(result["final_bounds"], (0.0, 5.0, 6.0, 16.0, 11.0, 10.0))

    def test_rotated_element_origins_follow_proxy_transform(self):
        model = {"elements": [{
            "from": [0, 0, 0], "to": [32, 8, 8],
            "rotation": {"origin": [16, 4, 4], "axis": "z", "angle": 22.5},
        }]}
        result = normalize_to_block(model)
        proxy_element = result["model"]["elements"][0]
        self.assertAlmostEqual(proxy_element["rotation"]["origin"][0], 8.0)
        self.assertAlmostEqual(proxy_element["rotation"]["origin"][2], 8.0)
        self.assertGreaterEqual(proxy_element["rotation"]["origin"][1], 0.0)
        bounds = geometry_bounds(result["model"])
        self.assertTrue(all(-1e-5 <= v <= 16.0 + 1e-5 for v in bounds))

    @staticmethod
    def _box(element, solid=True):
        faces = {name: {"uv": [0, 0, 16, 16], "texture": "#all"}
                 for name in ("north", "south", "east", "west", "up", "down")}
        if not solid:
            faces.pop("up")
        return {**element, "faces": faces}

    def test_gui_fit_normalizes_flat_and_cubic_models_to_same_visible_edge(self):
        # A flat slab and a full cube have the same AABB long edge but very
        # different isometric projections. Both must land on the target so the
        # slot reads consistently, which AABB-only normalization cannot do.
        def visible_long_edge(model):
            from item_icon_preview import visible_projected_measurements
            measured = visible_projected_measurements(
                model, lambda _ref: None, pixels_per_unit=16)
            bounds = measured["bounds"]
            return max(bounds[2] - bounds[0], bounds[3] - bounds[1]) * VANILLA_BLOCK_GUI["scale"][0]

        slab = {"elements": [self._box({"from": [0, 7, 0], "to": [16, 9, 16]})]}
        cube = {"elements": [self._box({"from": [0, 0, 0], "to": [16, 16, 16]})]}
        fitted_slab = fit_gui_projection(slab, lambda _ref: None)
        fitted_cube = fit_gui_projection(cube, lambda _ref: None)
        self.assertAlmostEqual(visible_long_edge(fitted_slab["model"]), GUI_ICON_TARGET_PX, delta=0.6)
        self.assertAlmostEqual(visible_long_edge(fitted_cube["model"]), GUI_ICON_TARGET_PX, delta=0.6)

    def test_layered_target_full_block_and_smaller(self):
        # >=1 block fits the full vanilla edge; below one block is proportional.
        self.assertAlmostEqual(gui_icon_target_px(16.0), GUI_ICON_TARGET_PX)
        self.assertAlmostEqual(gui_icon_target_px(48.0), GUI_ICON_TARGET_PX)  # multiblock capped
        self.assertAlmostEqual(gui_icon_target_px(8.0), GUI_ICON_TARGET_PX * 0.5)
        self.assertAlmostEqual(gui_icon_target_px(4.0), GUI_ICON_TARGET_PX * 0.25)

    def test_gui_fit_honours_explicit_smaller_target(self):
        from item_icon_preview import visible_projected_measurements
        cube = {"elements": [self._box({"from": [0, 0, 0], "to": [16, 16, 16]})]}
        small_target = GUI_ICON_TARGET_PX * 0.5
        fitted = fit_gui_projection(cube, lambda _ref: None, target_px=small_target)
        m = visible_projected_measurements(fitted["model"], lambda _ref: None, pixels_per_unit=16)
        b = m["bounds"]
        edge = max(b[2] - b[0], b[3] - b[1]) * VANILLA_BLOCK_GUI["scale"][0]
        self.assertAlmostEqual(edge, small_target, delta=0.6)

    def test_floor_anchor_puts_short_model_bottom_on_slot_floor(self):
        from item_icon_preview import visible_projected_measurements
        # 矮而宽的模型(高度2<16)贴底后,可见下边缘应等于满格方块槽底基准。
        flat = {"elements": [self._box({"from": [0, 0, 0], "to": [16, 2, 16]})]}
        fitted = fit_gui_projection(flat, lambda _ref: None,
                                    target_px=GUI_ICON_TARGET_PX * 0.5, floor_anchor=True)
        b = visible_projected_measurements(fitted["model"], lambda _ref: None,
                                           pixels_per_unit=16)["bounds"]
        self.assertAlmostEqual(b[3], GUI_FLOOR_Y, delta=0.3)
        # 水平方向仍居中
        self.assertLess(abs((b[0] + b[2]) * 0.5), 0.25)

    def test_centre_fit_keeps_full_block_on_floor_and_centre(self):
        from item_icon_preview import visible_projected_measurements
        cube = {"elements": [self._box({"from": [0, 0, 0], "to": [16, 16, 16]})]}
        fitted = fit_gui_projection(cube, lambda _ref: None)  # floor_anchor=False
        b = visible_projected_measurements(fitted["model"], lambda _ref: None,
                                           pixels_per_unit=16)["bounds"]
        self.assertAlmostEqual(b[3], GUI_FLOOR_Y, delta=0.3)
        self.assertLess(abs((b[1] + b[3]) * 0.5), 0.25)

    def test_gui_fit_centres_an_off_centre_shape(self):
        from item_icon_preview import visible_projected_measurements
        # A tall post pushed to the back-right corner projects well off centre.
        post = {"elements": [self._box({"from": [13, 2, 13], "to": [16, 14, 16]})]}
        fitted = fit_gui_projection(post, lambda _ref: None)
        measured = visible_projected_measurements(
            fitted["model"], lambda _ref: None, pixels_per_unit=16)
        bounds = measured["bounds"]
        centre_x = (bounds[0] + bounds[2]) * 0.5 * VANILLA_BLOCK_GUI["scale"][0]
        centre_y = (bounds[1] + bounds[3]) * 0.5 * VANILLA_BLOCK_GUI["scale"][0]
        self.assertLess(abs(centre_x), 0.25)
        self.assertLess(abs(centre_y), 0.25)
        gb = geometry_bounds(fitted["model"])
        self.assertTrue(all(-16.0 <= v <= 32.0 for v in gb), gb)

    def test_generated_display_context_wrapper_is_idempotently_unwrapped(self):
        original = {"type": "minecraft:model", "model": "dwelling_craft:block/teacup"}
        gui = {"type": "minecraft:model", "model": "dwelling_craft:item_icons/teacup/variant_0"}
        wrapped = wrap_gui_only(gui, original)
        self.assertEqual(unwrap_generated_gui_select(wrapped, "dwelling_craft"), original)
        self.assertEqual(wrapped["cases"][0]["when"], "gui")

    def test_normalizer_replaces_nested_gui_models_but_preserves_world_fallback(self):
        source = {
            "type": "minecraft:select", "property": "minecraft:display_context",
            "cases": [{"when": "gui", "model": {
                "type": "minecraft:model", "model": "dwelling_craft:block/board"}}],
            "fallback": {"type": "minecraft:model", "model": "dwelling_craft:block/board"},
        }
        updated = replace_gui_case_model_ids(source, {
            "dwelling_craft:block/board": "dwelling_craft:item_icons/board/variant_0"})
        self.assertEqual(collect_model_ids(updated["cases"][0]["model"]),
                         ["dwelling_craft:item_icons/board/variant_0"])
        self.assertEqual(collect_model_ids(updated["fallback"]), ["dwelling_craft:block/board"])
        self.assertEqual(unwrap_generated_gui_select(updated, "dwelling_craft"), source["fallback"])


if __name__ == "__main__":
    unittest.main()
