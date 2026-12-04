"""End-to-end checks that icon overrides flow through the generator unchanged."""
import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))

import json
import tempfile
import unittest
from pathlib import Path

from engine import project as project_paths
from engine.icons.icon_overrides import effective_params, load_overrides, save_overrides
from engine.project import overrides_root
from engine.icons.item_icon_proxy import VANILLA_BLOCK_GUI


class IconOverrideE2ETests(unittest.TestCase):
    def test_offset_roundtrip(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            save_overrides({"mug": {"offset_x": 1.2, "offset_y": -0.8,
                                    "target_px": 9.5, "anchor": "floor", "yaw": 10}}, root)
            loaded = load_overrides(root)
            params = effective_params("mug", {"target_px": 15.7, "floor_anchor": False}, loaded)
            self.assertEqual(params["target_px"], 9.5)
            self.assertTrue(params["floor_anchor"])
            self.assertEqual(params["offset_x"], 1.2)
            self.assertEqual(params["offset_y"], -0.8)
            self.assertEqual(params["yaw"], 10.0)
            self.assertTrue(params["overridden"])

    def test_manifest_records_effective_params(self):
        # The generator writes offset/yaw/source into the manifest so the validator
        # can check the tuned target instead of assuming slot centre. Verify the
        # project manifest has these keys on every entry.
        manifest = json.loads((project_paths.ROOT / "item_icons_manifest.json").read_text(encoding="utf-8"))
        fresh = [e for e in manifest.get("items", {}).values() if "gui_target_px" in e]
        self.assertTrue(fresh, "no generator-owned manifest entries")
        for entry in fresh:
            for key in ("offset_x", "offset_y", "yaw", "source_override", "overridden"):
                self.assertIn(key, entry)

    def test_generator_preserves_vanilla_display(self):
        # 几何/偏移只translate元素，不改 display.gui；唯一例外是显式给过 yaw 的物品——
        # 那是刻意的相机旋转（rotation[1] = 225 + yaw），不是漏改。
        assets = project_paths.assets_root()
        overrides = load_overrides(overrides_root())
        for path in sorted((assets / "models/item_icons").glob("*/variant_*.json")):
            item = path.parent.name
            yaw = float(overrides.get(item, {}).get("yaw", 0.0) or 0.0)
            model = json.loads(path.read_text(encoding="utf-8"))
            gui = model.get("display", {}).get("gui", {})
            expected_rotation = [VANILLA_BLOCK_GUI["rotation"][0],
                                 VANILLA_BLOCK_GUI["rotation"][1] + yaw,
                                 VANILLA_BLOCK_GUI["rotation"][2]]
            self.assertEqual(gui.get("rotation"), expected_rotation, str(path))
            self.assertEqual(gui.get("translation"), VANILLA_BLOCK_GUI["translation"], str(path))


if __name__ == "__main__":
    unittest.main()
