import unittest

import icon_tuner as T
from icon_overrides import load_overrides
from project_paths import overrides_root
from normalize_item_icons import collect_model_ids, resolve_gui_sources


class TunerPreviewTests(unittest.TestCase):
    """预览必须和落盘 proxy 走同一条几何路径，否则本地微调就是自欺欺人。"""

    def test_gui_source_falls_back_when_proxy_parent_has_no_geometry(self):
        # arch 的 GUI 模型是本项自己的 proxy，其 parent 是原版 minecraft:block/block 模板(无 elements)。
        # 只解一层 parent 会得到 0 个源，预览因此报 "no GUI source geometry"，而生成器因为有
        # fallback 兜底早就正常出图——两边走了两条路。这里钉住兜底顺序。
        import json
        definition = json.loads((T.ITEMS_DIR / "arch.json").read_text(encoding="utf-8"))
        sources, status, ids = resolve_gui_sources(definition.get("model", {}), T.ASSETS, T.MOD_ID)
        self.assertEqual(status, "ok")
        self.assertTrue(sources, "arch 的 GUI 源不该为空")
        self.assertTrue(any(m.get("elements") for _r, _s, m, _p in sources))

    def test_render_icon_covers_every_registered_item(self):
        failures = []
        for item_id in T.item_ids():
            try:
                image, report = T.render_icon(item_id, {})
            except Exception as exc:  # noqa: BLE001 - 测试要收集全部失败项
                failures.append(f"{item_id}: {exc}")
                continue
            self.assertEqual(image.size, (T.ICON_SIZE, T.ICON_SIZE))
            self.assertIn("target_px", report)
        self.assertEqual(failures, [], "这些物品预览渲染失败: " + "; ".join(failures))

    def test_extra_yaw_turns_the_camera_and_keeps_the_geometry(self):
        # 额外朝向只改 display 旋转：预览必须出图、相机角度正确，且模型没被转坏。
        base, base_report = T.render_icon("wardrobe", {})
        turned, report = T.render_icon("wardrobe", {"yaw": 45})
        self.assertEqual(report["gui_rotation"], [30.0, 270.0, 0.0])
        self.assertEqual(base_report["gui_rotation"], [30.0, 225.0, 0.0])
        self.assertNotEqual(base.tobytes(), turned.tobytes(), "换了视角画面却完全一样")
        # 长边仍落在该物品的目标尺寸附近（换视角不该把图标放大或缩小失控）。
        # report 的 bounds 是投影单位（未乘 GUI scale 0.625），target_px 是槽内像素。
        scale = 0.625
        target = report["target_px"]
        width = (report["bounds"][2] - report["bounds"][0]) * scale
        height = (report["bounds"][3] - report["bounds"][1]) * scale
        self.assertLess(max(width, height), target * 1.35,
                        f"yaw 后可见尺寸失控: {width:.2f}x{height:.2f} / target {target}")

    def test_preview_matches_shipped_proxy_for_every_item(self):
        # 用该物品已保存的 override 作为候选：这时预览应当与落盘 proxy 逐像素一致。
        overrides = load_overrides(overrides_root())
        diffs = []
        for item_id in T.item_ids():
            image, _report = T.render_icon(item_id, dict(overrides.get(item_id, {})))
            thumb = T.render_thumb(item_id)
            self.assertIsNotNone(thumb, f"{item_id} 没有 proxy")
            a, b = image.convert("RGBA"), _decode(thumb)
            if a.size != b.size:
                diffs.append(f"{item_id}: size {a.size} vs {b.size}")
                continue
            if a.tobytes() == b.tobytes():
                continue
            if _shaded(item_id, overrides):
                # 滑杆是"面阴影强度"，贴图只能整体乘：两者是近似关系，比亮度均值。
                if abs(_luma(a) - _luma(b)) > 4.0:
                    diffs.append(f"{item_id}: 亮度均值 {_luma(a):.1f} vs {_luma(b):.1f}")
                continue
            worst = max((abs(pa - pb) for pa, pb in zip(a.tobytes(), b.tobytes())), default=0)
            if worst > 1:
                diffs.append(f"{item_id}: 最大通道差 {worst}")
        self.assertEqual(diffs, [], "预览与 proxy 不一致: " + "; ".join(diffs[:8]))


    def test_preview_without_candidate_is_the_game_value(self):
        # 前端"默认态"= 游戏内值：不给候选时预览必须与落盘 proxy 逐像素一致，
        # 否则左栏和放大预览就是两张不同的图（茶杯被撑成一整格那次就是这么来的）。
        diffs = []
        for item_id in T.item_ids():
            image, _report = T.render_preview(item_id, None)
            thumb = _decode(T.render_thumb(item_id))
            a, b = image.convert("RGBA"), thumb.convert("RGBA")
            if a.tobytes() == b.tobytes():
                continue
            if _shaded(item_id, load_overrides(overrides_root())):
                if abs(_luma(a) - _luma(b)) > 4.0:
                    diffs.append(f"{item_id}: 亮度均值 {_luma(a):.1f} vs {_luma(b):.1f}")
                continue
            worst = max((abs(pa - pb) for pa, pb in zip(a.tobytes(), b.tobytes())), default=0)
            if worst > 1:
                diffs.append(f"{item_id}(±{worst})")
        self.assertEqual(diffs, [], "无候选预览与 proxy 不一致: " + ", ".join(diffs[:8]))

    def test_report_separates_automatic_and_free_fields(self):
        # 控件要显示"游戏内实际值"，同时也得知道哪部分是生成器自动算的、哪部分是用户调的。
        image, report = T.render_preview("tea_cup", None)
        self.assertAlmostEqual(report["target_px"], report["auto"]["target_px"], places=2)
        self.assertLess(report["target_px"], 15.7, "小物件的预览目标不该被拉满一整格")
        self.assertEqual(report["anchor"], "auto")
        _, tuned = T.render_preview("tea_cup", {"target_px": 9.0, "anchor": "floor"})
        self.assertAlmostEqual(tuned["target_px"], 9.0, places=2)
        self.assertLess(tuned["auto"]["target_px"], 9.0)
        self.assertEqual(tuned["anchor"], "floor")


class TunerServerLogicTests(unittest.TestCase):
    """保存/重置要把 proxy 一起带到正确状态，不然左栏和游戏会对不上。"""

    def test_removing_an_override_counts_as_a_geometry_change(self):
        # 回归：旧实现只遍历"新 override 里还有的"物品，删掉的那项永远不会重生成，
        # 于是保存后点重置，左栏格子停在调过的样子。
        previous = {"tea_cup": {"target_px": 9.9, "shade": "game"}, "beer_mug": {"target_px": 8.4}}
        current = {"beer_mug": {"target_px": 8.4}}
        stale, removed = T.geometry_changes(current, previous)
        self.assertEqual(removed, ["tea_cup"])
        self.assertEqual(stale, [])

    def test_shade_edits_now_need_a_rebuild(self):
        # 明暗已经烘进贴图（gui_shade.py），不再只是预览参数：改明暗必须重生成 proxy，
        # 否则贴图副本不会更新，游戏里看到的还是旧亮度。
        stale, removed = T.geometry_changes({"x": {"shade_strength": 0.8}},
                                            {"x": {"shade_strength": 1.0}})
        self.assertEqual((stale, removed), (["x"], []))
        # 只有 note 是纯记录，改它不重建。
        stale, removed = T.geometry_changes({"x": {"note": "hi"}}, {"x": {}})
        self.assertEqual((stale, removed), ([], []))

    def test_incremental_save_never_wipes_other_items(self):
        # 事故复盘：页面里那份 override 是几小时前加载的，整份回写会抹掉这期间别人存的项。
        # 现在默认只 set 自己动过的那一项。
        previous = {"a": {"target_px": 12.0}, "b": {"shade_strength": 0.8}, "c": {"source": "x:y"}}
        merged, mode, error = T.apply_override_payload(previous, {"set": {"a": {"target_px": 13.0}}})
        self.assertIsNone(error)
        self.assertEqual(mode, "merge")
        self.assertEqual(merged["b"], {"shade_strength": 0.8})
        self.assertEqual(merged["c"], {"source": "x:y"})
        self.assertEqual(merged["a"], {"target_px": 13.0})

    def test_reset_removes_only_named_items(self):
        previous = {"a": {"target_px": 12.0}, "b": {"target_px": 9.0}}
        merged, mode, error = T.apply_override_payload(previous, {"remove": ["a"]})
        self.assertEqual((mode, error), ("merge", None))
        self.assertEqual(sorted(merged), ["b"])

    def test_full_replace_stays_available_for_snapshot_restore(self):
        merged, mode, error = T.apply_override_payload({"a": {}}, {"items": {"b": {}}})
        self.assertEqual((mode, error), ("replace", None))
        self.assertEqual(sorted(merged), ["b"])

    def test_changed_geometry_is_regenerated(self):
        stale, removed = T.geometry_changes({"x": {"target_px": 12.0}}, {"x": {"target_px": 9.0}})
        self.assertEqual((stale, removed), (["x"], []))


def _luma(image) -> float:
    pixels = [p for p in image.convert("RGBA").get_flattened_data() if p[3] > 128]
    if not pixels:
        return 0.0
    return sum(0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2] for p in pixels) / len(pixels)


def _shaded(item_id: str, overrides: dict) -> bool:
    return abs(float(overrides.get(item_id, {}).get("shade_strength", 1.0)) - 1.0) > 1e-3


def _decode(b64: str):
    import base64, io
    from PIL import Image
    return Image.open(io.BytesIO(base64.b64decode(b64)))


if __name__ == "__main__":
    unittest.main()