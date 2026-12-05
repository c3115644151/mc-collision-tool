#!/usr/bin/env python3
"""Gate: every engine entry point actually runs, not just imports.

Three times now a mechanical move left a name behind inside a function body --
variant_labels, block_mesh, build_block_mesh. Compileall and the import gate both stay
green, because Python only resolves those names at call time. This gate calls one cheap
entry per engine package against a project-less or minimal fixture.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path


from engine import mesh  # noqa: E402
from engine.collision import boxes, solve  # noqa: E402
from engine.collision.metrics import measure_collision  # noqa: E402
from engine.icons import gui_measure, item_icon_proxy  # noqa: E402
from engine.icons import panel as icon_panel  # noqa: E402
from engine.model import family  # noqa: E402
from engine.studio import artifacts, cells, icon_server, index, java_payload, jobs, pieces, server  # noqa: E402


class MeshEntriesTest(unittest.TestCase):
    def test_shape_variants_answers_a_block_that_does_not_exist(self):
        rows = mesh.shape_variants("example:block/absent")
        self.assertIsInstance(rows, list)
        self.assertTrue(all("state" in row for row in rows))

    def test_variant_states_answers_a_block_that_does_not_exist(self):
        self.assertEqual(mesh.variant_states("example:block/absent"), [])

    def test_atlas_for_no_refs_is_a_transparent_sheet(self):
        atlas, rects, size = mesh.atlas_for_refs([])
        self.assertEqual(rects, {})
        self.assertEqual(size, (0, 0))


class StudioEntriesTest(unittest.TestCase):
    def test_anchor_triple_falls_back_to_the_origin(self):
        self.assertEqual(cells.anchor_triple("example:block/absent"), (0, 0, 0))

    def test_cell_offset_of_the_first_cell_is_the_origin(self):
        self.assertEqual(cells.cell_offset_of("0,0,0"), [0, 0, 0])

    def test_facing_cell_keeps_an_unrotated_cell(self):
        self.assertEqual(cells.facing_cell({"px": "1", "py": "0", "facing": "east"}), ("0,0,0", [0, 0, 0]))

    def test_blockstate_stamp_answers_a_block_that_does_not_exist(self):
        self.assertIsInstance(pieces.blockstate_stamp("example:block/absent"), (int, float))

    def test_artifact_names_is_a_list(self):
        self.assertIsInstance(artifacts.artifact_names(), list)

    def test_shipped_shapes_is_a_mapping(self):
        self.assertIsInstance(index.shipped_shapes(), dict)

    def test_java_payload_answers_a_block_that_does_not_exist(self):
        answered = java_payload.java_payload("example:block/absent")
        self.assertEqual(answered.get("lines"), [])

    def test_jobs_payload_has_a_jobs_list(self):
        self.assertIsInstance(jobs.jobs_payload().get("jobs"), list)

    def test_studio_script_serves_the_page_without_a_bisect(self):
        served = server.studio_script(set())
        self.assertIn(b"function main(", served)


class IconEntriesTest(unittest.TestCase):
    def test_measure_returns_a_centre_for_a_cube(self):
        model = {"elements": [{"from": [0, 0, 0], "to": [16, 16, 16]}]}
        self.assertIn("center", gui_measure.measure(model))

    def test_vanilla_slot_png_is_eighteen_pixels(self):
        from io import BytesIO

        from PIL import Image

        image = Image.open(BytesIO(icon_panel.vanilla_slot_png()))
        self.assertEqual(image.size, (18, 18))

    def test_icon_server_names_its_page(self):
        self.assertTrue((icon_server._STATIC / "icon_tuner.html").is_file())

    def test_geometry_bounds_wraps_one_element(self):
        model = {"elements": [{"from": [0, 0, 0], "to": [16, 16, 16]}]}
        self.assertEqual(tuple(item_icon_proxy.geometry_bounds(model)), (0.0, 0.0, 0.0, 16.0, 16.0, 16.0))



class ProxyEntriesTest(unittest.TestCase):
    """The proxy modules are split; every split entry must answer a real call."""

    def test_gui_icon_target_px_of_a_full_block_is_the_measured_edge(self):
        self.assertAlmostEqual(item_icon_proxy.gui_icon_target_px(16.0), 15.7, places=3)

    def test_geometry_bounds_answers_six_numbers(self):
        model = {"elements": [{"from": [0, 0, 0], "to": [16, 16, 16]}]}
        bounds = item_icon_proxy.geometry_bounds(model)
        self.assertEqual(len(bounds), 6)

    def test_collect_model_ids_reads_a_plain_model(self):
        ids = item_icon_proxy.collect_model_ids({"type": "minecraft:model", "model": "example:x"})
        self.assertEqual(ids, ["example:x"])

    def test_wrap_gui_only_builds_a_display_context_select(self):
        wrapped = item_icon_proxy.wrap_gui_only({"type": "minecraft:model", "model": "example:gui"},
                                               {"type": "minecraft:model", "model": "example:world"})
        self.assertEqual(wrapped["type"], "minecraft:select")
        self.assertEqual(wrapped["property"], "minecraft:display_context")
        self.assertEqual(wrapped["fallback"]["model"], "example:world")

    def test_unwrap_leaves_a_plain_model_alone(self):
        plain = {"type": "minecraft:model", "model": "example:world"}
        self.assertEqual(item_icon_proxy.unwrap_generated_gui_select(plain, "example"), plain)


class CollisionEntriesTest(unittest.TestCase):
    """The collision layer's real entries, after the generate/run split moved names between modules."""

    @staticmethod
    def _cube(rotation=None):
        return {"from": [0, 0, 0], "to": [8, 8, 8], "rotation": rotation,
                "faces": {face: {"texture": "#solid", "uv": [0, 0, 1, 1]}
                          for face in ("north", "south", "east", "west", "up", "down")}}

    def test_compress_adaptive_answers_a_tilted_cube(self):
        tilted = self._cube({"origin": [0, 0, 0], "angles": [0, 0, 30], "raw": {"angle": 30}})
        main, rotated = boxes.compress_adaptive([tilted], res=8, seg_count=2)
        self.assertTrue(main or rotated)
        self.assertTrue(all(len(box) == 6 for box in main + rotated))

    def test_measure_collision_of_a_box_covering_its_cube_is_full(self):
        metrics = measure_collision([self._cube()], [(0, 0, 0, 8, 8, 8)], 8)
        self.assertEqual(metrics["miss_voxels"], 0)
        self.assertEqual(metrics["air_voxels"], 0)
        self.assertEqual(metrics["coverage_percent"], 100.0)

    def test_solve_command_runs_the_solver_as_a_module(self):
        command = solve.solve_command(Path("model.bbmodel"), Path("out.json"), 8, "fast")
        self.assertIn("-m", command)
        self.assertIn("engine.collision.run", command)
        self.assertIn("--allow-exposure", command)

    def test_studio_solve_flags_are_the_solver_flags(self):
        self.assertEqual(jobs.SOLVE_MODES["fast"][1], solve.MODES["fast"])
        self.assertEqual(jobs.SOLVE_MODES["exact"][1], solve.MODES["exact"])


class FamilyEntriesTest(unittest.TestCase):
    """Colour families differ only in data; a wrong default silently rewrites every dye."""

    def test_single_prefers_the_named_part(self):
        parts = {"single": "cabinet_3", "double_start": "cabinet_1"}
        self.assertEqual(family.Family(base="cabinet", parts=parts).single, "cabinet_3")

    def test_single_falls_back_to_the_geometry(self):
        self.assertEqual(family.Family(base="tent", geometry="tent_geometry").single, "tent_geometry")

    def test_variants_keep_the_facing_and_omit_an_unrotated_pose(self):
        spec = family.Family(base="sleeping_bag")
        state = family.blockstate_for(spec, [("north", "single", "sleeping_bag_white", None),
                                            ("east", "single", "sleeping_bag_white", 90)])
        self.assertEqual(state["variants"]["facing=north"],
                         {"model": "dwelling_craft:block/sleeping_bag_white"})
        self.assertEqual(state["variants"]["facing=east"]["y"], 90)

    def test_multipart_names_the_part_only_when_there_are_several(self):
        packed = family.Family(base="tent", geometry="tent_geometry", blockstate="multipart")
        self.assertEqual(family.blockstate_for(packed, [("north", "single", "white_tent", 0)])
                         ["multipart"][0]["when"], {"facing": "north"})
        assembled = family.Family(base="cabinet", parts={"single": "cabinet_3"},
                                  blockstate="multipart")
        self.assertEqual(family.blockstate_for(assembled, [("north", "single", "cabinet_3_oak", None)])
                         ["multipart"][0]["when"], {"facing": "north", "part": "single"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
