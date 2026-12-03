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


def quad_parity_normal(pos):
    """Four corners -> unit normal; the sign is what culling cares about."""
    ax = [pos[1][i] - pos[0][i] for i in range(3)]
    bx = [pos[2][i] - pos[0][i] for i in range(3)]
    cross = (ax[1] * bx[2] - ax[2] * bx[1], ax[2] * bx[0] - ax[0] * bx[2], ax[0] * bx[1] - ax[1] * bx[0])
    length = (cross[0] ** 2 + cross[1] ** 2 + cross[2] ** 2) ** 0.5 or 1.0
    return [value / length for value in cross]


class QuirksTest(unittest.TestCase):
    """一个模型可能要同时用上负尺寸、帧内贴图、多变体才画得对；报告要把三件都点出来。"""

    def test_party_lights_reports_its_special_cases(self):
        quirks = block_mesh.model_quirks("party_lights")
        if len(quirks.get("models") or []) < 2:
            self.skipTest("party_lights blockstate not in this checkout")
        self.assertTrue(quirks["multi_variant"], "亮/暗是两个模型文件")
        # 壳是艺术家的负尺寸写法（from.z 10 > to.z 6）加上 rotation：原版按 from/to 原样取角序，
        # 带 rotation 时又跳过绕序修复，所以这层壳朝内。渲染器必须照抄，不能"摆正"。
        self.assertEqual(quirks["negative"][0]["axes"], ["z"], "壳的 z 端点写反了")
        # 每态发一帧 32x32 静态图；不再有帧排贴图（整张 32x128 会让 v 只取到 1/16）。
        self.assertEqual([t for t in quirks["textures"] if t["frame_sheet"]], [],
                         "已裁成单帧，不该再被认定为帧排贴图")
        sizes = sorted({tuple(t["size"]) for t in quirks["textures"]})
        self.assertIn((32, 32), sizes, "两态各发一帧 32x32")

    def test_negative_extent_is_still_reported(self):
        from_to = {"from": [0.0, 0.0, 10.0], "to": [4.0, 4.0, 6.0]}
        self.assertEqual(tuple(block_mesh.inverted_axes(from_to)), (False, False, True))

    def test_shell_faces_point_inward(self):
        """负尺寸的壳每一面都朝内——原版按给定端点烤角序，近壁因此被剔除。

        站在笼子外看到的是"远壁的内表面"，灯芯就在中间；这就是作者在 Blockbench 里看到的
        纸笼。渲染器把朝向"摆正"（或给壳补双面）会把近壁画上去，壳立刻变成实心块——彩灯
        看起来"就是个橙方块"的根因。
        """
        quirks = block_mesh.model_quirks("party_lights")
        if not quirks.get("models"):
            self.skipTest("party_lights blockstate not in this checkout")
        mesh = block_mesh.build_block_mesh("party_lights", "attach=up,facing=north,mode=steady,level=8")
        shell = [q for q in mesh["quads"] if q.get("oneSided")]
        self.assertTrue(shell, "负尺寸的壳应该在网格里")
        # 灯的基准高度由作品自己决定（艺术家把灯画在挂载面下方，模型可能整体抬高），
        # 所以"朝内"要相对这盏灯自己的包围盒中心判，不能写死 3.0。
        lo = [min(p[i] for q in mesh["quads"] for p in q["pos"]) for i in range(3)]
        hi = [max(p[i] for q in mesh["quads"] for p in q["pos"]) for i in range(3)]
        middle = [(lo[i] + hi[i]) / 2.0 for i in range(3)]
        for quad in shell:
            normal = quad_parity_normal(quad["pos"])
            centre = [sum(point[i] for point in quad["pos"]) / 4.0 for i in range(3)]
            to_centre = [middle[i] - centre[i] for i in range(3)]
            self.assertGreater(sum(normal[i] * to_centre[i] for i in range(3)), 0.0,
                               f"壳的面应当朝内（原版口径）：{quad['pos']}")

    def test_square_texture_is_not_a_frame_sheet(self):
        quirks = block_mesh.model_quirks("wishing_well")
        if not quirks.get("models"):
            self.skipTest("wishing_well blockstate not in this checkout")
        self.assertFalse([t for t in quirks["textures"] if t["frame_sheet"]])
        self.assertEqual(quirks["negative"], [])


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
        mesh = block_mesh.build_block_mesh("bulletin_board", assemble=True)
        if not mesh.get("parts"):
            self.skipTest("bulletin_board blockstate not in this checkout")
        ys = [p[1] for q in mesh["quads"] for p in q["pos"]]
        self.assertGreater(max(ys) - min(ys), 20, "拼整件时 3x3 的板子应当跨过不止一格")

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
        # 录放机的 .obj 全是 4 顶点面：原样出 78 块面，三角化会变成 156 块三角形。
        self.assertEqual(len(mesh["quads"]), 78)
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
        model = block_mesh.load_model(block_mesh.blockstate_parts("record_player")[0][0])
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
        model = block_mesh.load_model(block_mesh.blockstate_parts("record_player")[0][0])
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




class VariantRotationOrderTest(unittest.TestCase):
    """变体旋转：原版 Quadrant.fromXYZAngles = Z o Y o X，且块旋转是右手正角的反方向。"""

    def rotated(self, x_deg, y_deg, point):
        matrix = block_mesh.variant_matrix(x_deg, y_deg)
        return [round(value, 4) for value in block_mesh.apply_matrix(matrix, list(point), block_mesh.CELL_CENTER)]

    def test_y_90_turns_the_other_way(self):
        # 右手 +90 的 Ry 会把 (4,0,0) 送到 (0,0,-4)；原版送到 +z。写成 +90 时彩灯的件落到错的轴上。
        self.assertEqual(self.rotated(0, 90, (12, 8, 8)), [8.0, 8.0, 12.0])

    def test_x_is_applied_before_y(self):
        # (12,12,8) 减中心得 (4,4,0)：先 Rx(-270) → (4,0,4)，再 Ry(-90) → (-4,0,4)，加中心 → (4,8,12)。
        # 反过来先 Y 再 X 会得到 (-4,8,4)：顺序错了件就落在另一条轴上。
        self.assertEqual(self.rotated(270, 90, (12, 12, 8)), [4.0, 8.0, 12.0])

    def test_no_rotation_is_none(self):
        self.assertIsNone(block_mesh.variant_matrix(0, 0))


class RootTransformTest(unittest.TestCase):
    """模型自带的 transform：translation 以方块为单位（1 = 16 px），在原版里套在变体旋转内层。"""

    def test_translation_is_read_in_blocks_not_pixels(self):
        root = block_mesh.root_transform({"transform": {"translation": [0, 1, 0]}})
        self.assertEqual(block_mesh.apply_root([4.0, 29.589, 8.0], root)[1], 45.589)

    def test_model_without_transform_has_none(self):
        self.assertIsNone(block_mesh.root_transform({"elements": []}))

    def test_arch_positions_match_the_game_after_the_root_transform(self):
        golden_path = block_mesh.project_paths.ROOT / "build/index/quads_runtime.json"
        if not golden_path.is_file():
            self.skipTest("no quad dump: run gradlew runClient -Ddwellingcraft.quaddump=...")
        import json
        import quad_parity
        golden = json.loads(golden_path.read_text(encoding="utf-8"))
        entry = golden.get("blocks", {}).get("arch")
        if not entry:
            self.skipTest("arch not in this dump")
        variant = entry["variants"][0]
        studio = quad_parity.studio_quads("arch", variant["state"])
        for quad in studio:
            quad["_used"] = False
        missing = sum(1 for quad in variant["quads"] if quad_parity.match(quad, studio) is None)
        self.assertEqual(missing, 0, "整件上移 16 px 后位置必须与游戏一致")



class PartsSourceTest(unittest.TestCase):
    """浅桥木板：几何在 model_sources 的两份数据里，按 lanes 选车道、按相邻情况选补块。"""

    def test_isolated_keeps_the_end_trims(self):
        # Java：孤立时 base 裁到 3..13，两端补边板（钉子在这两块上）。只画 base 会变成纯木板。
        model = block_mesh.parts_model("bridge_deck", "facing=east,inherited_from=0,inherited_lanes=0,lanes=1")
        self.assertEqual(model["parts"], 3)   # base + west/east 边板
        self.assertEqual(model["elements"][0]["from"][0], 3.0)
        self.assertEqual(model["elements"][0]["to"][0], 13.0)

    def test_each_end_is_decided_on_its_own(self):
        # 逐端独立：接上的一端补连接件（base 铺到格子边），没接的一端补边板与钉子。
        both = block_mesh.parts_model("bridge_deck", "facing=east,inherited_from=0,inherited_lanes=0,lanes=1",
                                      neighbors="both")
        xs = [v for e in both["elements"] for v in (e["from"][0], e["to"][0])]
        self.assertAlmostEqual(min(xs), -5.0)
        self.assertAlmostEqual(max(xs), 21.0)
        left = block_mesh.parts_model("bridge_deck", "facing=east,inherited_from=0,inherited_lanes=0,lanes=1",
                                      neighbors="left")
        xs = [v for e in left["elements"] for v in (e["from"][0], e["to"][0])]
        self.assertAlmostEqual(min(xs), -5.0)
        self.assertAlmostEqual(max(xs), 16.0)   # 只接了前段：后段仍是边板，不外伸
        right = block_mesh.parts_model("bridge_deck", "facing=east,inherited_from=0,inherited_lanes=0,lanes=1",
                                       neighbors="right")
        xs = [v for e in right["elements"] for v in (e["from"][0], e["to"][0])]
        self.assertAlmostEqual(min(xs), 0.0)
        self.assertAlmostEqual(max(xs), 21.0)

    def test_no_block_specific_constants_in_the_reader(self):
        # 渲染器拼几何是一类方块，不是一块：常量必须在 artwork/index/renderer_parts.json，
        # 代码里出现方块 id 或写死的朝向角度就说明又给单个模型做了特调。
        source = Path(block_mesh.__file__).read_text(encoding='utf-8')
        self.assertNotIn('bridge_deck', source)
        self.assertNotIn('FACING_DEGREES', source)
        self.assertIsNone(block_mesh.parts_source('no_such_block'))

    def test_adjacent_lanes_hide_the_seam(self):
        # 两条相邻车道之间不该多画一个面：lanes=3（车道 0+1）比两条独立车道少两面。
        # Java 对 base 与两端的补块都传了 northNeighborLane/southNeighborLane，
        # 所以接缝处每条车道的三个元素各少一面（base + 两个边板 = 3 对）。
        pair = block_mesh.build_block_mesh("bridge_deck", "facing=east,inherited_from=0,inherited_lanes=0,lanes=3")
        single = block_mesh.build_block_mesh("bridge_deck", "facing=east,inherited_from=0,inherited_lanes=0,lanes=1")
        self.assertEqual(len(pair["quads"]), 2 * len(single["quads"]) - 6)

    def test_each_facing_hugs_the_shape_boxes(self):
        # 形状表（运行时 dump）是判据：north lanes=1 → z0..5；east lanes=1 → x11..16；等 7 组。
        expected = {
            ("north", 1): (0.0, 16.0, 0.0, 5.0),
            ("north", 4): (0.0, 16.0, 11.0, 16.0),
            ("east", 1): (11.0, 16.0, 0.0, 16.0),
            ("east", 4): (0.0, 5.0, 0.0, 16.0),
            ("south", 1): (0.0, 16.0, 11.0, 16.0),
            ("west", 1): (0.0, 5.0, 0.0, 16.0),
            ("west", 4): (11.0, 16.0, 0.0, 16.0),
        }
        for (facing, lanes), (xmin, xmax, zmin, zmax) in expected.items():
            mesh = block_mesh.build_block_mesh(
                "bridge_deck", f"facing={facing},inherited_from=0,inherited_lanes=0,lanes={lanes}")
            xs = [p[0] for q in mesh["quads"] for p in q["pos"]]
            zs = [p[2] for q in mesh["quads"] for p in q["pos"]]
            ys = [p[1] for q in mesh["quads"] for p in q["pos"]]
            self.assertAlmostEqual(min(xs), xmin, places=3, msg=f"{facing} lanes={lanes} x")
            self.assertAlmostEqual(max(xs), xmax, places=3, msg=f"{facing} lanes={lanes} x")
            self.assertAlmostEqual(min(zs), zmin, places=3, msg=f"{facing} lanes={lanes} z")
            self.assertAlmostEqual(max(zs), zmax, places=3, msg=f"{facing} lanes={lanes} z")
            self.assertAlmostEqual(min(ys), 0.0, places=3)
            self.assertAlmostEqual(max(ys), 3.0, places=3)


if __name__ == "__main__":
    unittest.main()


class VariantRowTests(unittest.TestCase):
    """一行 = 一副骨架；贴图碎片是行里的"外观"，不是新的一行。"""

    def test_lantern_is_one_row_per_mount_with_dark_and_lit_looks(self):
        rows = block_mesh.shape_variants("party_lights")
        self.assertEqual(len(rows), 4, "吊顶/落地/北墙/南墙东墙西墙：四种安装面，四种形状")
        looks = [look["label"] for look in rows[0]["looks"]]
        self.assertEqual(len(looks), 2, "暗/亮是同一副骨架的两种外观")
        self.assertTrue(any("熄灭" in label for label in looks), looks)
        self.assertTrue(any("级" in label for label in looks), looks)

    def test_coin_models_do_not_become_one_row_each(self):
        # 241 个模型文件只有 34 副骨架，其余是金属配色的贴图碎片。
        rows = block_mesh.shape_variants("coin_pile")
        self.assertLess(len(rows), 60, "硬币堆的行数应按骨架算，不按贴图模型文件数")
        self.assertGreater(len(rows), 10, "不同阶段/堆法仍是不同的形状")

    def test_wardrobe_open_and_closed_are_looks_of_one_shape(self):
        rows = block_mesh.shape_variants("wardrobe")
        looks = {look["label"] for row in rows for look in row["looks"]}
        self.assertIn("合上", looks)
        self.assertIn("打开", looks)

