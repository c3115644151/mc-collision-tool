"""Texture-alpha-aware orthographic preview bounds for GUI item icons.

公开门面。实现按职责拆开：着色与根变换（preview_shade）、贴图解码与引用解析（preview_sprites）、
投影渲染与深度缓冲（preview_render）、可见量测与 GUI 平移（preview_measure）。
"""
from __future__ import annotations

from engine.icons.preview_shade import (
    ALPHA_CUTOUT, FACE_IDS, FACE_SHADE, FACE_VERTICES,
    GUI_VIEW_DIR, ROOT_ORIGIN_DEFAULTS, SHADE_FLAT, SHADE_GAME,
    SHADE_PROFILES, SHADE_STRENGTH_MAX, SHADE_STRENGTH_MIN, _face_outward_normal,
    _mat_apply, _mat_mul, _root_axis_rotations, _rotate_about_axis,
    apply_alpha_cutout, apply_root_transform, apply_shade_strength, clamp_shade_strength,
    face_is_front_facing, gui_rotation_matrix, gui_screen_point, np_zero_ids,
    root_origin, shade_profile, shade_strength_profile,
)
from engine.icons.preview_sprites import (
    PROJECT_ROOT, WATER_SPRITES, _SPRITE_CACHE, _WATER_FILE_CACHE,
    _load_sprite_uncached, load_sprite, project_water_sprites, resolve_texture_reference,
    sprite_name, tinted_water_sprite,
)
from engine.icons.preview_render import (
    _coefficients, _element_points, _project_view, _render_projected_depth_buffer,
    render_projected_icon,
)
from engine.icons.preview_measure import (
    project_gui_translation, visible_projected_bounds, visible_projected_measurements,
)
