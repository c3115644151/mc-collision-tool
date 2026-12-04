"""Pieces and their labels: which cells a state draws, what each row is called, and where overrides hit.

公开门面：状态在 piece_states，行与命名在 piece_rows，格子与对账在 piece_cells。"""
from __future__ import annotations

from engine.studio.piece_states import (
    DIRECTIONS, apply_state, default_state, resolve_state,
    state_entry, variant_label,
)
from engine.studio.piece_states import (_quirks)
from engine.studio.piece_rows import (
    block_spec, label_groups, shape_variants_for,
)
from engine.studio.piece_rows import (_lanes_label, _shape_table_variants)
from engine.studio.piece_cells import (_labelled_variants, 
    blockstate_stamp, piece_cells, piece_game_cells, piece_overlay,
    shipped_cells, unsynced_cells,
)
from engine.studio.piece_cells import (_non_numeric_props, _placement_item, _row_for)
