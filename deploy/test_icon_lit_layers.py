import base64
import io
import json
import unittest
from pathlib import Path

import icon_tuner as T
from PIL import Image


class IconLitLayerTests(unittest.TestCase):
    """烛台/吊灯/石围火堆的图标必须是"点燃"的样子。

    世界模型用 multipart 或独立火焰元素表现燃烧，图标只取一个 GUI 模型，所以这些火焰
    层必须显式合成进图标；合成后火焰元素还要按 shade:false 渲染，否则 0.40 的侧面
    压暗会把亮黄色火焰画成暗橄榄绿。
    """

    LIT_ITEMS = ("candle_holder", "chandelier", "stone_fire_pit")

    def _sources(self, item_id: str):
        definition = json.loads((T.ITEMS_DIR / f"{item_id}.json").read_text(encoding="utf-8"))
        sources, status, _ids = T.resolve_icon_sources(item_id, definition.get("model", {}),
                                                       T.ASSETS, T.MOD_ID, None)
        self.assertTrue(sources, f"{item_id}: {status}")
        return sources[0][2]

    def test_lit_items_carry_unshaded_flame_elements(self):
        for item_id in self.LIT_ITEMS:
            model = self._sources(item_id)
            flames = [e for e in model.get("elements", []) if e.get("shade") is False]
            self.assertTrue(flames, f"{item_id}: 没有合成火焰层")
            flame_textures = {str(face.get("texture")) for e in flames
                              for face in (e.get("faces") or {}).values()
                              if isinstance(face, dict)}
            refs = {model.get("textures", {}).get(t[1:], "") for t in flame_textures
                    if t.startswith("#")}
            self.assertTrue(any("flame" in ref or "fire" in ref for ref in refs),
                            f"{item_id}: 火焰层没引用火焰贴图 {refs}")

    def test_rendered_icons_show_warm_pixels(self):
        def warm(image) -> int:
            pixels = [p for p in image.convert("RGBA").get_flattened_data() if p[3] > 128]
            return sum(1 for p in pixels if p[0] > 180 and p[1] > 110 and p[2] < 130)

        for item_id in self.LIT_ITEMS:
            data = T.render_thumb(item_id, size=128)
            self.assertIsNotNone(data, f"{item_id}: 没有 proxy")
            image = Image.open(io.BytesIO(base64.b64decode(data)))
            self.assertGreater(warm(image), 30, f"{item_id}: 图标里看不到火焰（暖色像素过少）")


if __name__ == "__main__":
    unittest.main()
