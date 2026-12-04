#!/usr/bin/env python3
"""
多格属性映射的自检：不看渲染，只看算术。

判定标准（全部可执行）：
1. 每个格子的局部坐标落在 0..16，且按格原点平移回去能还原原模型的包围盒；
2. layer/column/row 与 DecorativeStructureBlock 的取法一致（layer=y, column=x, row=z）；
3. 锚点偏移与 super() 参数一致：dx = column - anchorColumn，等等。

跑法：python tools/deploy/test_collision_cell_map.py（或 mcmodel gate gate-cell-map）
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'collision'))

from engine.collision.multiblock import cell_property_map, extents, emit_state_map, to_local, split_all_boxes, compute_cell_origins


def check_round_trip():
    # 一个 32x16x32 的实心方块 = 2x1x2 格，格边界 x:16 / z:16
    boxes = [(0.0, 0.0, 0.0, 32.0, 16.0, 32.0)]
    grid = {'x': [16.0], 'z': [16.0]}
    origins = compute_cell_origins(grid, {'x': 0.0, 'y': 0.0, 'z': 0.0},
                                   {'x': 32.0, 'y': 16.0, 'z': 32.0})
    cells = split_all_boxes(boxes, grid)
    assert len(cells) == 4, f"应切成 4 格，实际 {len(cells)}"

    for key, cell_boxes in cells.items():
        for local in (to_local(b, origins, grid) for b in cell_boxes):
            for v in local:
                assert 0.0 <= v <= 16.0, f"局部坐标越界: {local}"

    # 平移回去要还原原体积（每格 volume 之和 = 原体积）
    total = 0.0
    for key, cell_boxes in cells.items():
        for b in cell_boxes:
            total += (b[3] - b[0]) * (b[4] - b[1]) * (b[5] - b[2])
    assert abs(total - 32.0 * 16.0 * 32.0) < 1e-6, f"体积不守恒: {total}"


def check_property_map():
    grid = {'x': [16.0], 'z': [16.0]}
    mapping = cell_property_map(grid, (0, 0, 1))
    assert set(mapping) == {(0, 0, 0), (1, 0, 0), (0, 0, 1), (1, 0, 1)}
    m = mapping[(1, 0, 0)]
    assert (m['layer'], m['column'], m['row']) == (0, 1, 0), m
    assert (m['dx'], m['dy'], m['dz']) == (1, 0, -1), m

    ext = extents(mapping)
    assert ext == {'minY': 0, 'maxY': 0, 'minX': 0, 'maxX': 1,
                   'minZ': -1, 'maxZ': 0,
                   'anchorLayer': 0, 'anchorColumn': 0, 'anchorRow': 1}, ext


def check_emit():
    grid = {'x': [16.0], 'z': [16.0]}
    mapping = cell_property_map(grid, (0, 0, 0))
    local_by_cell = {k: [(0.0, 0.0, 0.0, 16.0, 16.0, 16.0)] for k in mapping}
    out = emit_state_map(local_by_cell, mapping)
    assert 'super(properties, 0, 0, 0, 1, 0, 1, 0, 0, 0);' in out, out
    assert 'Map.entry("0,0,0"' in out
    assert 'Map.entry("0,1,1"' in out
    # 四个格都有碰撞 -> 不该出现 occupies 覆写
    assert 'boolean occupies' not in out, out


def check_non_rectangular():
    grid = {'x': [16.0], 'y': [16.0], 'z': [16.0]}
    mapping = cell_property_map(grid, (0, 0, 0))
    local_by_cell = {k: [] for k in mapping}
    local_by_cell[(0, 0, 0)] = [(0.0, 0.0, 0.0, 16.0, 16.0, 16.0)]
    out = emit_state_map(local_by_cell, mapping)
    assert 'boolean occupies' in out, out
    assert 'Map.entry("0,0,0"' in out
    assert 'Map.entry("1,0,0"' not in out, "空格子不该出现在 SHAPES 里"


if __name__ == '__main__':
    check_round_trip()
    check_property_map()
    check_emit()
    check_non_rectangular()
    print("cell map tests passed")