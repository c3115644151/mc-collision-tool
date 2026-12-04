"""GUI 图标代理的常量：原版 GUI 相机、目标像素、清单文件名、贴底高度。"""
from __future__ import annotations


# The single authoritative GUI display for a block-shaped item: assets/minecraft/models/block/block.json.
# Every proxy inherits it unchanged. Yaw 225 looks at a model's -Z (front) and +X sides,
# which is the three-quarter view vanilla uses; yaw 45 shows the back face.
VANILLA_BLOCK_GUI = {
    "rotation": [30.0, 225.0, 0.0],
    "translation": [0.0, 0.0, 0.0],
    "scale": [0.625, 0.625, 0.625],
}
# Art decision recorded by the generator next to the project so validators read one
# expectation instead of recomputing their own (a stale recomputation is what made
# facing-aware items 42 degrees off after the GUI camera convention changed).
ITEM_ICON_MANIFEST = "item_icons_manifest.json"
# Vanilla models used only to carry a display transform inside a composite GUI model.
TRANSFORM_CARRIER_MODELS = frozenset({"minecraft:block/block"})
TARGET_BLOCK_SIZE = 16.0
MAX_PROJECTED_ICON_PIXELS = 15.74
GUI_ICON_TARGET_PX = 15.7
"""Visible long edge of a full-block GUI icon in slot pixels (16px slot).

This is the measured size of a vanilla full block / furnace GUI icon: the
[30,225,0] isometric projection of a 16x16x16 block at scale 0.625 spans
~15.7px, i.e. it nearly touches the 16px slot edge. A block-sized model is
fitted to this edge; a genuinely smaller model gets a proportional target
via ``gui_icon_target_px`` so it is not inflated to a full slot.
"""
# 满格方块经 GUI 相机投影后的可见下边缘(投影单位, 未乘 0.625 scale)。
# 矮模型(<1格)贴底时把可见下边缘对齐到这里, 等于原版贴地件的贴地表现。
GUI_FLOOR_Y = 12.5625
