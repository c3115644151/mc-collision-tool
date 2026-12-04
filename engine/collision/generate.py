"""碰撞箱生成：体素化（voxel）、斜面分段与去重合并（boxes）、Java 输出（java）。

公开门面：外部只 import 这里，三个实现模块只彼此 import。"""
from __future__ import annotations

from engine.collision.parse_model import cube_aabb, load_cubes
from engine.collision.voxel import VoxelGrid, compress_voxels
from engine.collision.java import format_boxlist, main, to_java
from engine.collision.boxes import (compress_adaptive, dedupe_boxes, merge_exact_union_boxes,
                                   segment_rotated)


if __name__ == '__main__':
    main()
