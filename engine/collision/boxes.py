"""旋转 cube 的分段阶梯与 box 去重/合并。"""
from __future__ import annotations

import math

import numpy as np

from engine.collision.parse_model import cube_aabb, inverse_rotate_point
from engine.collision.voxel import VoxelGrid, compress_voxels


def _is_gradient(cube, res=8):
    """检测 cube 是否斜面(旋转立方体 = 斜面, 如斜腿)。
    旋转 cube 的几何是斜的, 轴对齐 box 无法精确贴合, 需分段处理。"""
    if cube.get('rotation'):
        return 'y'
    return None


def segment_rotated(cube, seg_count=3, res=16):
    """把旋转 cube 沿最优轴分成 seg_count 段阶梯碰撞箱。
    每段用体素中心逆旋转采样, 得到该段的紧凑 AABB (空气率远小于整体外接盒)。

    防护 (薄元素/退化段):
    - AABB 直径 < 3 单位 (薄条/面片): 直接返回外接 AABB 单 box (分段无意义)
    - 段无命中体素: 跳过
    - 段边界非法 (负数/超出 AABB): 夹紧
    返回 [(x0,y0,z0,x1,y1,z1)] — 至少 1 段 (兜底外接 AABB)。
    """
    from engine.collision.parse_model import inverse_rotate_point
    aabb = cube_aabb(cube)
    x0, y0, z0, x1, y1, z1 = aabb
    # 薄元素防护: 最小边 < 3 单位 → 分段没意义, 直接外接盒
    if min(x1 - x0, y1 - y0, z1 - z0) < 3.0:
        return [aabb]
    rot = cube['rotation']
    origin = rot['origin']
    frm = cube['from']
    to = cube['to']
    f_min = (min(frm[0], to[0]), min(frm[1], to[1]), min(frm[2], to[2]))
    f_max = (max(frm[0], to[0]), max(frm[1], to[1]), max(frm[2], to[2]))
    rot = cube['rotation']
    origin = rot['origin']
    frm = cube['from']
    to = cube['to']
    f_min = (min(frm[0], to[0]), min(frm[1], to[1]), min(frm[2], to[2]))
    f_max = (max(frm[0], to[0]), max(frm[1], to[1]), max(frm[2], to[2]))
    # 体素命中：对 AABB 内所有体素中心做一次逆旋转判定。逐点 Python 循环在 30 单位的
    # 元素上要几秒（十格件 fast 路径实测 57 s），这里同一组运算按数组做一遍。
    starts = (int(round(x0 * res)), int(round(y0 * res)), int(round(z0 * res)))
    stops = (int(round(x1 * res)), int(round(y1 * res)), int(round(z1 * res)))
    if any(stop <= start for start, stop in zip(starts, stops)):
        return [aabb]
    arrays = [(np.arange(start, stop) + 0.5) / res for start, stop in zip(starts, stops)]
    x = arrays[0][:, None, None] - origin[0]
    y = arrays[1][None, :, None] - origin[1]
    z = arrays[2][None, None, :] - origin[2]
    x, y, z = np.broadcast_arrays(x, y, z)
    rx, ry, rz = (math.radians(value) for value in rot['angles'])
    x, y = x * math.cos(-rz) - y * math.sin(-rz), x * math.sin(-rz) + y * math.cos(-rz)
    x, z = x * math.cos(-ry) + z * math.sin(-ry), -x * math.sin(-ry) + z * math.cos(-ry)
    y, z = y * math.cos(-rx) - z * math.sin(-rx), y * math.sin(-rx) + z * math.cos(-rx)
    x += origin[0]; y += origin[1]; z += origin[2]
    inside = ((f_min[0] <= x) & (x <= f_max[0]) & (f_min[1] <= y) & (y <= f_max[1])
              & (f_min[2] <= z) & (z <= f_max[2]))
    if not inside.any():
        return [aabb]
    local = np.argwhere(inside)                      # (n, 3) 局部体素下标
    absolute = local + np.asarray(starts)            # 模型体素坐标

    def segs_for_axis(axis):
        """沿 axis 切 seg_count 段, 每段取命中体素的紧凑 AABB（对体素边界对齐）。"""
        lo, hi = aabb[axis], aabb[axis + 3]
        step = (hi - lo) / seg_count
        positions = absolute[:, axis] / res
        out = []
        for index in range(seg_count):
            s_lo = lo + index * step
            s_hi = lo + (index + 1) * step
            picked = (s_lo <= positions) & (positions < s_hi)
            if not picked.any():
                continue
            chunk = absolute[picked]
            low = chunk.min(axis=0) / res
            high = (chunk.max(axis=0) + 1) / res
            out.append((low[0], low[1], low[2], high[0], high[1], high[2]))
        return out

    best = None
    for axis in range(3):
        segs = segs_for_axis(axis)
        if not segs:
            continue
        box_vol = sum((b[3] - b[0]) * (b[4] - b[1]) * (b[5] - b[2]) for b in segs)
        true_vol = len(local) / (res * res * res)
        air = (box_vol - true_vol) / box_vol if box_vol else 1.0
        if best is None or air < best[0]:
            best = (air, segs)
    if best is None:
        return [aabb]
    return best[1]


def merge_exact_union_boxes(boxes):
    """Merge boxes that share one whole face while the other two axes match exactly.

    A source element split across a cell boundary leaves pieces that abut on the
    boundary plane; merging them restores the authored part instead of leaving a
    seam a player can catch on.
    """
    current = _dedupe_exact([tuple(round(float(value), 6) for value in box) for box in boxes])
    merged = True
    while merged:
        merged = False
        for left in range(len(current)):
            for right in range(left + 1, len(current)):
                union = _union_if_touching(current[left], current[right])
                if union is None:
                    continue
                current[left] = union
                current.pop(right)
                merged = True
                break
            if merged:
                break
    return current


def _dedupe_exact(boxes):
    seen, out = set(), []
    for box in boxes:
        if box not in seen:
            seen.add(box)
            out.append(box)
    return out


def _union_if_touching(left, right):
    """Return the merged box when the pair abuts on exactly one axis, else None."""
    for axis in range(3):
        others = [index for index in range(3) if index != axis]
        if any(left[index] != right[index] or left[index + 3] != right[index + 3]
               for index in others):
            continue
        low = min(left[axis], right[axis])
        high = max(left[axis + 3], right[axis + 3])
        if left[axis + 3] == right[axis] or right[axis + 3] == left[axis]:
            box = [left[index] for index in range(6)]
            box[axis], box[axis + 3] = low, high
            return tuple(round(value, 6) for value in box)
    return None


def dedupe_boxes(boxes, res=16):
    """按体素网格量化去重 (嵌套双壳/重合元素在 res 分辨率下归并出相同 box)。"""
    seen = set()
    out = []
    for b in boxes:
        key = tuple(round(v / (1.0 / res)) for v in b)
        if key not in seen:
            seen.add(key)
            out.append(b)
    return out


def compress_adaptive(cubes, res=16, seg_count=3, skip_rotated_decor=True):
    """自适应合并: 非旋转 cube 精确体素化合并; 旋转 cube 处理。

    【斜体处理】skip_rotated_decor=True (默认 — 报备模式):
    非轴向旋转元素 (22.5°/45°/135° 等) 尝试分段贴合 (segment_rotated, 沿斜度阶梯),
    得到低空气率的分段结果。若分段拟合后仍空气率过高 (>25%), 分离到 rotated 报备。

    返回 (main_boxes, rotated_boxes)。
    - main: 箱体/箱盖/屋脊 精确 + 斜体分段贴合(分段拟合优时)
    - rotated: 仅空气率过高的斜体(外接 AABB 报备, 由人类决定)
    轴向 (0/90/180/270) 旋转并入 main。
    """
    from engine.collision.parse_model import cube_aabb
    main = []
    rotated = []
    for cube in cubes:
        if cube.get('rotation'):
            r = cube['rotation']
            ang = max(abs(a) for a in r.get('angles', [0, 0, 0])) % 180
            if ang == 0:
                ang = abs(r.get('raw', {}).get('angle', 0)) % 180
            if ang not in (0, 90):
                # 斜体: 分段贴合 (沿斜度阶梯, 低空气率)
                segs = segment_rotated(cube, seg_count=seg_count, res=res)
                # 评估分段空气率
                seg_vol = sum((s[3]-s[0])*(s[4]-s[1])*(s[5]-s[2]) for s in segs)
                if segs:
                    vg = VoxelGrid(res); g, o, dims = vg.build_grid_np([cube])
                    tv = int(g.sum())
                    seg_air = (seg_vol - tv/(res*res*res)) / seg_vol if seg_vol else 1.0
                else:
                    seg_air = 1.0
                if seg_air <= 0.25 or skip_rotated_decor is False:
                    # 分段贴合优 → 并入 main
                    main.extend(segs if segs else [cube_aabb(cube)])
                else:
                    # 分段拟合空气率过高 → 分离报备 (外接 AABB)
                    rotated.append(cube_aabb(cube))
                continue
            main.append(cube_aabb(cube))
        else:
            vg = VoxelGrid(res)
            g, o, dims = vg.build_grid_np([cube])
            main.extend(compress_voxels(g, o, dims[0], dims[1], dims[2], res))
    return dedupe_boxes(main, res), dedupe_boxes(rotated, res)
