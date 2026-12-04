"""Mesh engine: model files, atlas packing, quads, state variants, quirks, assembly."""
from __future__ import annotations

from engine.mesh.constants import ATLAS_MAX, CELL_CENTER, CELL_PROPS, FACE_AXES, FACE_CORNERS, FACE_SHADE, MAX_CELL, TILE
from engine.mesh.files import frame_zero, load_model, resolve_ref, texture_image
from engine.mesh.atlas import atlas_for, atlas_for_refs, element_refs
from engine.mesh.geometry import apply_matrix, apply_root, element_matrix, inverted_axes, is_flat, order_two_sided, quad_positions, quads_for, root_transform, rotate_corners, uv_corners, variant_matrix
from engine.mesh.states import blockstate, blockstate_parts, face_textures, model_geometry, multipart_matches, representative_multipart, representative_props, state_covered, state_models, variant_props, variant_states
from engine.mesh.shapes import mesh_canonical, mesh_signature, shape_key, shape_variants
from engine.mesh.quirks import fits_one_cell, model_quirks, obj_quads, obj_texture_ref, part_bbox, plugin_mesh
from engine.mesh.api import atlas_image_for_block, atlas_png, atlas_png_for_block, build_block_mesh, build_mesh, cell_offset, main
# underscore helpers for engine-internal callers
from engine.mesh.shapes import _drop_identical_rows, _label_groups, mesh_canonical
from engine.mesh.files import _model_file, _read_model_file
