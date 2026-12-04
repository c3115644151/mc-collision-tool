"""Build GUI-only item models normalized to Minecraft one-block model space.

公开门面：常量在 proxy_constants，几何/拟合/模型 id 改写分别是 proxy_geometry / proxy_fit / proxy_select。"""
from __future__ import annotations

from engine.icons.proxy_constants import (GUI_FLOOR_Y, GUI_ICON_TARGET_PX, ITEM_ICON_MANIFEST,
                                        MAX_PROJECTED_ICON_PIXELS, TARGET_BLOCK_SIZE,
                                        TRANSFORM_CARRIER_MODELS, VANILLA_BLOCK_GUI)
from engine.icons.proxy_geometry import (bake_root_transform, geometry_bounds,
                                        geometry_fingerprint, gui_icon_target_px,
                                        index_bbmodel_gui_transforms, normalize_to_block,
                                        rotate_for_display, rotate_relative_to_vanilla_gui,
                                        screen_jacobian, translation_for_screen)
from engine.icons.proxy_fit import fit_gui_projection
from engine.icons.proxy_select import (collect_model_ids, replace_gui_case_model_ids,
                                       replace_model_ids, unwrap_generated_gui_select,
                                       wrap_gui_only)
