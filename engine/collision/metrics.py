#!/usr/bin/env python3
"""碰撞体素度量：模型几何与碰撞盒的体积对齐。

measure_collision 两侧都体素化，倾斜元素按它真实占的薄片计数，而不是包围盒；
调用方（engine/collision/run.py 的 deploy_collision 与项目侧审计脚本）只读返回的
计数和百分比，不再关心帧怎么建。
"""
import numpy as np

from engine.collision.generate import VoxelGrid
from engine.collision.parse_model import cube_aabb


def _solid_cube(box):
    """A collision box as a cube whose six faces are opaque, so it fills its voxels.

    VoxelGrid treats a cube with fewer than five textured faces as a hollow shell
    and only marks thin plates; a collision box carries volume, so every face is
    declared.
    """
    return {
        'index': None,
        'name': 'collision',
        'from': [box[0], box[1], box[2]],
        'to': [box[3], box[4], box[5]],
        'rotation': None,
        'faces': {face: {'texture': '#solid', 'uv': [0, 0, 1, 1]}
                  for face in ('north', 'south', 'east', 'west', 'up', 'down')},
    }


def _shared_grids(cube_sets, res):
    """Voxelise several cube lists into one shared voxel frame.

    build_grid derives its origin from the cubes it is handed, so two lists marked
    separately would sit in different frames and their overlap would mean nothing.
    One frame sized by the union keeps the comparison honest.
    """
    aabbs = [cube_aabb(cube) for cubes in cube_sets for cube in cubes]
    if not aabbs:
        return [], (0, 0, 0), (0, 0, 0)
    ox = int(min(aabb[0] for aabb in aabbs) * res)
    oy = int(min(aabb[1] for aabb in aabbs) * res)
    oz = int(min(aabb[2] for aabb in aabbs) * res)
    w = max(1, int(max(aabb[3] for aabb in aabbs) * res) - ox)
    h = max(1, int(max(aabb[4] for aabb in aabbs) * res) - oy)
    d = max(1, int(max(aabb[5] for aabb in aabbs) * res) - oz)
    # 逐体素标记在共享帧上是最慢的一步（512×768×256 的帧要 20 s）——改用同一套数组切片。
    grids = []
    for cubes in cube_sets:
        grid = np.zeros((w, h, d), dtype=bool)
        voxels = VoxelGrid(res)
        for cube in cubes:
            voxels.mark_cube_np(cube, grid, ox, oy, oz)
        grids.append(grid)
    return grids, (ox, oy, oz), (w, h, d)


def _limit_to_cell(grids, origin, dims, res):
    """Blank every voxel whose centre falls outside the 0..16 block cell.

    A shape cannot collide outside a block face, and a barrel tilted far enough to
    poke through one is not something the player can walk into. Measuring the whole
    model would report that protrusion as permanent missed collision, so the audit
    compares the part of the model that lives inside the cell.
    """
    ranges = []
    for axis, size in enumerate(dims):
        low = max(0, -origin[axis])
        high = min(size, 16 * res - origin[axis])
        ranges.append((low, high))
    (ix, jx), (iy, jy), (iz, jz) = ranges
    for grid in grids:
        if ix == 0 and iy == 0 and iz == 0 and jx == dims[0] and jy == dims[1] and jz == dims[2]:
            continue                     # 整块都在格内：没有要清掉的体素
        keep = np.zeros(dims, dtype=bool)
        keep[ix:jx, iy:jy, iz:jz] = True
        grid &= keep


def measure_collision(cubes, boxes, resolution):
    """Voxel volume of geometry vs collision boxes, at resolution voxels per block pixel.

    air_voxels is collision the model does not fill, miss_voxels is model the
    collision does not cover; the audit rejects a shape with too much of either.

    Both sides are voxelised, so a tilted element counts as the sliver it really is
    instead of its bounding box. Comparing against envelopes instead would punish
    the better shape: a stepped shape that follows a 15 degree tube covers it
    exactly, yet still leaves part of the tube's bounding box uncovered.
    """
    grids, origin, dims = _shared_grids(
        [list(cubes), [_solid_cube(box) for box in boxes]], resolution)
    if not grids:
        return {'render_voxels': 0, 'collision_voxels': 0, 'coverage_voxels': 0,
                'air_voxels': 0, 'miss_voxels': 0, 'air_percent': 0.0,
                'miss_percent': 0.0, 'coverage_percent': 0.0,
                'precision_percent': 0.0, 'resolution': resolution}
    _limit_to_cell(grids, origin, dims, resolution)
    # 三个数都是体素计数，数组求和就是定义本身；逐列求 z 跨度是当年为了避开 Python 逐体素循环。
    render_voxels = int(grids[0].sum())
    collision_voxels = int(grids[1].sum())
    overlap = int(np.logical_and(grids[0], grids[1]).sum())
    air_voxels = collision_voxels - overlap
    miss_voxels = render_voxels - overlap
    return {
        'render_voxels': render_voxels,
        'collision_voxels': collision_voxels,
        'coverage_voxels': overlap,
        'air_voxels': air_voxels,
        'miss_voxels': miss_voxels,
        'air_percent': 100.0 * air_voxels / render_voxels if render_voxels else 0.0,
        'miss_percent': 100.0 * miss_voxels / render_voxels if render_voxels else 0.0,
        'coverage_percent': 100.0 * overlap / render_voxels if render_voxels else 0.0,
        'precision_percent': 100.0 * overlap / collision_voxels if collision_voxels else 0.0,
        'resolution': resolution,
    }
