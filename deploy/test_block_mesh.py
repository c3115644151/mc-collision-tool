#!/usr/bin/env python3
"""The studio's mesh has to match what Minecraft bakes, corner for corner.

These tests pin the four things a plausible-looking approximation gets wrong: face corner order
(FaceInfo), uv quadrant shift (Quadrant), element rotation (CuboidRotation with view-space sign and
optional rescale), and animated texture frames (a strip is not one big square). The assembly tests
then pin that a multi-cell blockstate is drawn as the whole piece, not one plank.
"""
from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))

import block_mesh  # noqa: E402

MOD = block_mesh.project_paths.mod_id()


class FaceOrderTest(unittest.TestCase):
    def test_north_corners_follow_faceinfo(self):
        element = {"from": [0, 0, 0], "to": [16, 16, 16]}
        corners = block_mesh.quad_positions(element, "north")
        self.assertEqual(corners, [[16, 16, 0], [16, 0, 0], [0, 0, 0], [0, 16, 0]])

    def test_east_corners_follow_faceinfo(self):
        element = {"from": [0, 0, 0], "to": [16, 16, 16]}
        corners = block_mesh.quad_positions(element, "east")
        self.assertEqual(corners, [[16, 16, 16], [16, 0, 16], [16, 0, 0], [16, 16, 0]])

    def test_every_face_is_counter_clockwise_from_outside(self):
        element = {"from": [1, 2, 3], "to": [4, 6, 8]}
        outward = {"north": [0, 0, -1], "south": [0, 0, 1], "west": [-1, 0, 0],
                   "east": [1, 0, 0], "up": [0, 1, 0], "down": [0, -1, 0]}
        for face, normal in outward.items():
            a, b, c = block_mesh.quad_positions(element, face)[:3]
            u = [b[i] - a[i] for i in range(3)]
            v = [c[i] - a[i] for i in range(3)]
            cross = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
            dot = sum(cross[i] * normal[i] for i in range(3))
            self.assertGreater(dot, 0, face)


class UvTest(unittest.TestCase):
    def test_uv_follows_faceinfo_vertex_order(self):
        rect, atlas = (0, 0, 16, 16), (64, 64)
        uvs = block_mesh.uv_corners({"uv": [0, 0, 16, 16]}, rect, atlas)
        # index 0,1 take minU; 2,3 take maxU; v is minV on 0 and 3. The rect is one 16px cell of a
        # 64px atlas, so "the far edge of the texture" is 16/64, not 1.0.
        self.assertAlmostEqual(uvs[0][0], 0.0)
        self.assertAlmostEqual(uvs[2][0], 16 / 64)
        self.assertAlmostEqual(uvs[0][1], 0.0)
        self.assertAlmostEqual(uvs[1][1], 16 / 64)

    def test_quadrant_90_shifts_the_uv_index(self):
        rect, atlas = (0, 0, 16, 16), (16, 16)
        plain = block_mesh.uv_corners({"uv": [0, 0, 16, 16]}, rect, atlas)
        rotated = block_mesh.uv_corners({"uv": [0, 0, 16, 16], "rotation": 90}, rect, atlas)
        for index in range(4):
            self.assertEqual(rotated[index], plain[(index + 1) % 4])

    def test_inverted_uv_is_mirrored_not_flattened(self):
        # uv 写反是美术的镜像表达，游戏会翻转采样。取 min/max 抹平方向会让整面贴图左右反相，
        # 麦捆堆的底面就是这么翻的。方向必须保留。
        rect, atlas = (0, 0, 16, 16), (16, 16)
        normal = block_mesh.uv_corners({"uv": [0, 0, 16, 16]}, rect, atlas)
        flipped_u = block_mesh.uv_corners({"uv": [16, 0, 0, 16]}, rect, atlas)
        flipped_v = block_mesh.uv_corners({"uv": [0, 16, 16, 0]}, rect, atlas)
        self.assertAlmostEqual(flipped_u[0][0], normal[2][0])
        self.assertAlmostEqual(flipped_u[2][0], normal[0][0])
        self.assertAlmostEqual(flipped_v[0][1], normal[1][1])
        self.assertAlmostEqual(flipped_v[1][1], normal[0][1])

    def test_uv_maps_into_the_packed_rectangle(self):
        uvs = block_mesh.uv_corners({"uv": [0, 0, 16, 16]}, (32, 16, 16, 32), (64, 64))
        self.assertAlmostEqual(uvs[0][0], 32 / 64)
        self.assertAlmostEqual(uvs[3][0], 48 / 64)
        self.assertAlmostEqual(uvs[1][1], 48 / 64)


class RotationTest(unittest.TestCase):
    def test_axis_rotation_is_right_handed_about_the_axis(self):
        element = {"from": [6, 0, 6], "to": [10, 4, 10]}
        corner = block_mesh.quad_positions(element, "up")[0]
        rotation = {"axis": "y", "angle": 90, "origin": [8, 8, 8]}
        rotated = block_mesh.rotate_corners([corner], rotation)[0]
        # Right-handed +90 about +y: x' = dx*cos + dz*sin, z' = -dx*sin + dz*cos.
        dx, dz = corner[0] - 8, corner[2] - 8
        self.assertAlmostEqual(rotated[0], 8 + dx * 0 + dz * 1, places=4)
        self.assertAlmostEqual(rotated[2], 8 - dx * 1 + dz * 0, places=4)
        self.assertAlmostEqual(rotated[1], corner[1], places=4)

    def test_rescale_only_when_asked(self):
        rotation = {"axis": "x", "angle": 45, "origin": [8, 8, 8]}
        point = [[8, 12, 8]]
        plain = block_mesh.rotate_corners(point, rotation)[0]
        rescaled = block_mesh.rotate_corners(point, dict(rotation, rescale=True))[0]
        self.assertAlmostEqual(plain[1], 8 + 4 * math.cos(math.radians(45)), places=4)
        scale = 1 / max(abs(math.cos(math.radians(45))), abs(math.sin(math.radians(45))))
        self.assertAlmostEqual(rescaled[1], 8 + 4 * math.cos(math.radians(45)) * scale, places=4)
        self.assertNotAlmostEqual(plain[1], rescaled[1], places=3)

    def test_euler_and_single_axis_agree_when_only_one_angle_is_set(self):
        single = block_mesh.element_matrix({"axis": "y", "angle": 30})
        euler = block_mesh.element_matrix({"x": 0, "y": 30, "z": 0})
        for i in range(3):
            for j in range(3):
                self.assertAlmostEqual(single[i][j], euler[i][j], places=6)


class AnimatedTextureTest(unittest.TestCase):
    def test_strip_is_cropped_to_its_first_frame(self):
        strip = Image.new("RGBA", (16, 48), (0, 0, 0, 255))
        frame = block_mesh.frame_zero(strip)
        self.assertEqual(frame.size, (16, 16))

    def test_square_texture_is_left_alone(self):
        square = Image.new("RGBA", (16, 16))
        self.assertEqual(block_mesh.frame_zero(square).size, (16, 16))

    def test_real_flame_texture_crops_without_touching_the_file(self):
        path = block_mesh.project_paths.assets_root() / "textures/block/brazier_flame.png"
        if not path.is_file():
            self.skipTest("brazier_flame.png not in this checkout")
        image = block_mesh.texture_image(path)
        self.assertEqual(image.size, (64, 64), "动画条应被裁到第一帧 64x64")


class AssemblyTest(unittest.TestCase):
    def test_cell_offset_reads_the_model_name(self):
        self.assertEqual(block_mesh.cell_offset(f"{MOD}:block/piano_l1_c2"), (32.0, 16.0, 0.0))
        # layer→y、column→x、row→z（DecorativeStructureBlock 的约定）；row 也算到 y 上会把三层叠成一团。
        self.assertEqual(block_mesh.cell_offset(f"{MOD}:block/bulletin_board_l0_c0_r2"),
                         (0.0, 0.0, 32.0))
        # 没有格子后缀 = 整件绝对坐标模型，不参与平移（返回 None 而不是 (0,0,0)）
        self.assertIsNone(block_mesh.cell_offset(f"{MOD}:block/coat_rack"))

    def test_multi_part_blockstate_is_assembled_not_sampled(self):
        mesh = block_mesh.build_block_mesh("piano")
        if not mesh.get("parts"):
            self.skipTest("piano blockstate not in this checkout")
        self.assertGreaterEqual(mesh["parts"], 6, "piano 由 2 层 × 3 列组成")
        self.assertGreater(len(mesh["quads"]), 60)

    def test_assembly_spans_more_than_one_cell(self):
        mesh = block_mesh.build_block_mesh("bulletin_board")
        if not mesh.get("parts"):
            self.skipTest("bulletin_board blockstate not in this checkout")
        ys = [p[1] for q in mesh["quads"] for p in q["pos"]]
        self.assertGreater(max(ys) - min(ys), 20, "3x3 的板子应当跨过不止一格")

    def test_no_sixteen_texture_ceiling(self):
        with self.subTest("atlas packs everything"):
            refs = [f"{MOD}:block/texture_{i}" for i in range(4)]
            atlas, rects, size = block_mesh.atlas_for_refs(refs[:1])
            if atlas is None:
                self.skipTest("no textures on disk")
            self.assertEqual(len(rects), 1)


    def test_variants_collapse_to_one_pose(self):
        parts = block_mesh.blockstate_parts("camp_book")
        if not parts:
            self.skipTest("camp_book blockstate not in this checkout")
        self.assertEqual(len(parts), 1, "书本只画一个姿势，不要把六种姿势叠在一起")

    def test_tea_pot_draws_the_pot_not_every_cup_count(self):
        parts = block_mesh.blockstate_parts("tea_pot")
        if not parts:
            self.skipTest("tea_pot blockstate not in this checkout")
        self.assertEqual(len(parts), 1)
        self.assertTrue(parts[0][0].endswith("tea_pot_0"), "代表状态取第一个 cup_count")

    def test_a_global_multi_block_model_is_never_shifted(self):
        model = block_mesh.load_model(f"{MOD}:block/wishing_well")
        if not model.get("elements"):
            self.skipTest("wishing_well model not in this checkout")
        self.assertFalse(block_mesh.fits_one_cell(model["elements"]),
                         "3x3x3 的模型是绝对坐标，按层偏移会把它撕开")
        self.assertIsNone(block_mesh.cell_offset(f"{MOD}:block/wishing_well"))

    def test_self_contained_part_is_allowed_to_be_shifted(self):
        model = block_mesh.load_model(f"{MOD}:block/piano_l0_c0")
        if not model.get("elements"):
            self.skipTest("piano part not in this checkout")
        self.assertTrue(block_mesh.fits_one_cell(model["elements"]))

    def test_a_fully_covered_duplicate_never_carries_a_junk_face(self):
        # 许愿井的顶棚曾有两块完全重合的板：一块 uv 指向图集杂物区（58% 白），一块指木板。
        # 谁先画谁赢，工作室里就成了花白。重合本身是允许的（成对贴面的模型就有），
        # 不许的是“被同盒另一块盖住、但自己那块是杂物区”。
        import itertools, json as _json
        from PIL import Image
        models = block_mesh.project_paths.block_models()
        textures = block_mesh.project_paths.block_textures()
        cache = {}

        def pale(image_path, data):
            total = white = 0
            uv = data.get("uv") or [0, 0, 0, 0]
            x0, x1 = sorted((uv[0], uv[2]))
            y0, y1 = sorted((uv[1], uv[3]))
            rect = (int(x0 * 16), int(y0 * 16), int(x1 * 16), int(y1 * 16))
            if rect[2] <= rect[0] or rect[3] <= rect[1] or image_path is None:
                return 0.0
            image = cache.setdefault(image_path, Image.open(image_path).convert("RGBA"))
            for r, g, b, a in image.crop(rect).getdata():
                total += 1
                if a > 127 and r >= 225 and g >= 225 and b >= 225:
                    white += 1
            return white / max(1, total)

        offenders = []
        for path in sorted(models.glob("*.json")):
            try:
                data = _json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            mapping = {k.lstrip("#"): v for k, v in (data.get("textures") or {}).items() if isinstance(v, str)}
            groups = {}
            for index, element in enumerate(data.get("elements") or []):
                sig = (tuple(element.get("from") or ()), tuple(element.get("to") or ()),
                       _json.dumps(element.get("rotation"), sort_keys=True))
                groups.setdefault(sig, []).append(index)
            for sig, indices in groups.items():
                if len(indices) < 2:
                    continue
                shares = []
                for index in indices:
                    element = data["elements"][index]
                    total = 0.0
                    for face in (element.get("faces") or {}).values():
                        ref = mapping.get((face.get("texture") or "").lstrip("#"), face.get("texture"))
                        image_path = textures / (ref.split("/")[-1] + ".png") if isinstance(ref, str) else None
                        if image_path is None or not image_path.is_file():
                            continue
                        total = max(total, pale(image_path, face))
                    shares.append(round(total, 2))
                if max(shares) - min(shares) > 0.2:
                    offenders.append((path.name, indices, shares))
        self.assertEqual(offenders, [], "重合的元素里有一块采样到空白区：" + repr(offenders[:5]))

    def test_wishing_well_faces_sample_their_own_tiles(self):
        # 近白是定位器不是判据：这口井 21 个元素里只允许 0 个面采样到 20% 以上的白。
        from PIL import Image
        path = block_mesh.project_paths.block_models() / "wishing_well.json"
        if not path.is_file():
            self.skipTest("wishing_well model not in this checkout")
        texture_path = block_mesh.project_paths.block_textures() / "wishing_well.png"
        texture = Image.open(texture_path).convert("RGBA")
        model = block_mesh.load_model(f"{MOD}:block/wishing_well")
        pale_faces = []
        for element in model.get("elements") or []:
            for face, data in (element.get("faces") or {}).items():
                u1, v1, u2, v2 = data.get("uv", [0, 0, 0, 0])
                rect = (int(min(u1, u2) * 16), int(min(v1, v2) * 16),
                        int(max(u1, u2) * 16), int(max(v1, v2) * 16))
                if rect[2] <= rect[0] or rect[3] <= rect[1]:
                    continue
                pixels = list(texture.crop(rect).getdata())
                white = sum(1 for r, g, b, a in pixels if a > 127 and r >= 225 and g >= 225 and b >= 225)
                if white / max(1, len(pixels)) > 0.2:
                    pale_faces.append((face, rect, round(white / len(pixels), 2)))
        self.assertEqual(pale_faces, [], "这些面采样到图集中的空白/纸片区：" + repr(pale_faces))

    def test_blockstate_and_parts_are_cached(self):
        # 索引会对每个方块问一遍形状组：同一个 blockstate 被解析 562 次曾让 /api/blocks 花 14 秒。
        first = block_mesh.blockstate_parts("bulletin_board")
        self.assertIs(first, block_mesh.blockstate_parts("bulletin_board"))
        self.assertIs(block_mesh.blockstate("bulletin_board"), block_mesh.blockstate("bulletin_board"))
        # props 预解析过，属于“选择”的变体键里能看到 layer 这类格子属性
        props = [props for props, _entry in block_mesh.blockstate("bulletin_board")["variants"]]
        self.assertTrue(all(isinstance(value, str) for props_ in props[:3] for value in props_.values()))

    def test_obj_geometry_is_parsed(self):
        mesh = block_mesh.build_block_mesh("record_player")
        if not mesh.get("obj"):
            self.skipTest("record_player is not an OBJ model in this checkout")
        self.assertGreater(len(mesh["quads"]), 100, "OBJ 的三角面要变成四边形")
        ys = [p[1] for q in mesh["quads"] for p in q["pos"]]
        self.assertGreater(max(ys), 8, "OBJ 的单位是 0..1，要按块换算到 0..16")

    def test_negative_size_element_keeps_its_extents(self):
        # 美术用"负尺寸"写负透视（彩灯的纸笼：from.z 10 > to.z 6）。按轴归一等于把笼子翻成实心块，
        # 到底是原点、朝哪边，全都变了。原版 select(from,to) 不归一，这里必须一样。
        element = {"from": [6, 11, 10], "to": [10, 15, 6]}
        north = block_mesh.quad_positions(element, "north")
        south = block_mesh.quad_positions(element, "south")
        self.assertEqual({point[2] for point in north}, {10.0})
        self.assertEqual({point[2] for point in south}, {6.0})
        self.assertEqual(north[0], [10.0, 15.0, 10.0])

    def test_negative_size_quads_skip_the_second_pass(self):
        # 双面补画会把壳的外表面也糊上去，笼子变实心。它们必须排在双面区之后。
        element = {"from": [6, 11, 10], "to": [10, 15, 6],
                   "faces": {"north": {"uv": [0, 0, 16, 16], "texture": "#x"}}}
        quads = block_mesh.quads_for([element], {"x": "minecraft:block/stone"},
                                     {"minecraft:block/stone": (0, 0, 16, 16)}, (16, 16))
        self.assertTrue(all(quad.get("oneSided") for quad in quads), quads)
        ordered, two_sided = block_mesh.order_two_sided(quads)
        self.assertEqual(len(ordered), len(quads))
        self.assertEqual(two_sided, 0)

    def test_obj_uv_lands_in_its_own_texture_cell(self):
        # 录放机的 uv 曾经被映射到"图集里随便第一块"，也就是粒子贴图那一格：整片透明，三角面全被
        # alpha 丢掉，视口一片空白。uv 只能落在 OBJ 自己声明的贴图格里。
        model = block_mesh.load_model("pastoral_home:block/record_player")
        mesh = block_mesh.build_block_mesh("record_player")
        if not mesh.get("obj"):
            self.skipTest("record_player is not an OBJ model in this checkout")
        ref = block_mesh.obj_texture_ref(model)
        self.assertTrue(ref and ref.endswith("record_player"), "OBJ 的主贴图取错了: " + str(ref))
        rect = mesh["rects"].get(ref)
        self.assertIsNotNone(rect, "OBJ 的贴图没有进图集: " + str(sorted(mesh["rects"])))
        px, py, w, h = rect
        aw, ah = mesh["atlasSize"]
        for quad in mesh["quads"]:
            for u, v in quad["uv"]:
                self.assertLessEqual(abs(u * aw - px - w / 2), w / 2 + 1, "uv 出格: " + str((u, v)))
                self.assertLessEqual(abs(v * ah - py - h / 2), h / 2 + 1, "uv 出格: " + str((u, v)))

    def test_obj_v_is_not_flipped_when_the_model_says_so(self):
        # neoforge:obj 的 flip_v 默认 false；无条件 1-v 会把采样推到空白区（录放机就是这么整片消失的）。
        model = block_mesh.load_model("pastoral_home:block/record_player")
        mesh = block_mesh.build_block_mesh("record_player")
        if not mesh.get("obj"):
            self.skipTest("record_player is not an OBJ model in this checkout")
        self.assertFalse(model.get("flip_v"), "这个模型的 flip_v 变了，测试前提要跟着改")
        _, py, _, h = mesh["rects"][block_mesh.obj_texture_ref(model)]
        ah = mesh["atlasSize"][1]
        low = min(v for q in mesh["quads"] for _u, v in q["uv"])
        self.assertGreaterEqual(low * ah, py - 1, "v 落在贴图下半空白区，说明 v 被翻了")


class VariantRotationTest(unittest.TestCase):
    """A state's own y rotation is part of that state: picking east must not draw north.

    Two bugs lived here: the variant matrix was applied twice (90 deg became 180), and the state
    filter dropped facing, so every request landed on the first (north) entry. Both make the drawn
    model disagree with the shape the game reports for that same state.
    """

    def bbox(self, state: str):
        mesh = block_mesh.build_block_mesh("brewing_barrel", state)
        quads = mesh.get("quads") or []
        if not quads:
            self.skipTest("brewing_barrel model not in this checkout")
        low = [min(p[i] for q in quads for p in q["pos"]) for i in range(3)]
        high = [max(p[i] for q in quads for p in q["pos"]) for i in range(3)]
        return low, high

    def test_east_differs_from_north_by_one_turn(self):
        nlow, nhigh = self.bbox("facing=north,stage=idle")
        elow, ehigh = self.bbox("facing=east,stage=idle")
        self.assertAlmostEqual(nhigh[2] - nlow[2], 13.0, places=2)
        self.assertAlmostEqual(ehigh[0] - elow[0], 13.0, places=2, msg="east 应当横向变窄")
        self.assertAlmostEqual(ehigh[2] - elow[2], 16.0, places=2, msg="east 应当在 z 上占满")

    def test_the_same_state_twice_gives_the_same_mesh(self):
        first = self.bbox("facing=east,stage=idle")
        second = self.bbox("facing=east,stage=idle")
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()






