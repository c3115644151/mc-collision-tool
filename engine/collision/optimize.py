#!/usr/bin/env python3
"""碰撞求解的库：把模型体素化，按纹理覆盖判定实心/镂空，再压成盒。

这里曾经有两个 CLI 参数（--max-boxes / --max-air），实现方式是"扫 8 个分段挑一个"。
2026-11-30 实测否掉了它：一次 solve_zero_exposure 约 450 秒；同一模型在 seg=1/2/4/6 下输出
完全相同（7 box / 12.76%）。花一小时得到与默认相同的答案，不是一个旋钮，是假旋钮，已删除。

要改 box 数与空气率，走"求解一次 + 改结果"：
    python run.py <model> --json boxes.json
    python -m mcmodel run collision-apply --artifact boxes.json --block-id <id>
"""
import math

import numpy as np

from engine.collision.parse_model import load_cubes, merge_overlapping_hollow_cubes, all_bounds, cube_aabb
from engine.collision.generate import VoxelGrid, compress_voxels, compress_adaptive


def calc_air(grid, origin, w, h, d, res, boxes):
    """空气暴露率 = 碰撞箱体积 超出 模型渲染体积 的比例 (你的定义)。

    正确基准 (统一模型坐标, 逐体素):
      - 模型渲染体积 = 真几何占据体素数 (grid 中为真的体素)      → render_vol
      - 碰撞箱体积     = 被任何 box 覆盖的体素数 (box 盖住的体素) → coll_vol
      - 暴露率 = (coll_vol - render_vol) / render_vol * 100
        碰撞箱 > 渲染 = 多盖了不存在的空气 = 暴露。

    air > 0: 碰撞箱盖多了(空气暴露); air = 0: 完全贴合; 若有漏(<0)另计。
    """
    # 逐体素 × 逐盒子的 Python 循环在 10 格模型上要 11 分钟（十格件实测 ≈683 s）：
    # 体素数 ~1e5、盒数几十，内层是解释器比较。同样的判定写成"每个盒子对覆盖数组做一次切片赋值"
    # 就够——盒内的体素集合本来就是轴对齐区间，不需要逐点测试。
    geom = np.asarray(grid, dtype=bool)
    if geom.shape != (w, h, d):
        geom = geom.reshape(w, h, d)
    render_vol = int(geom.sum())
    if render_vol == 0:
        return 0.0
    covered = np.zeros((w, h, d), dtype=bool)
    dims = (w, h, d)
    for box in boxes:
        low = [box[axis] * res - origin[axis] for axis in range(3)]
        high = [box[axis + 3] * res - origin[axis] for axis in range(3)]
        # 整数体素 x 满足 low <= x < high  ⇔  ceil(low) <= x <= ceil(high)-1
        start = [max(0, math.ceil(low[axis] - 1e-9)) for axis in range(3)]
        stop = [min(dims[axis], math.ceil(high[axis] - 1e-9)) for axis in range(3)]
        if any(stop[axis] <= start[axis] for axis in range(3)):
            continue
        covered[start[0]:stop[0], start[1]:stop[1], start[2]:stop[2]] = True
    coll_vol = int(covered.sum())
    return (coll_vol - render_vol) / render_vol * 100


def give_planes_thickness(boxes, res=16, minimum=1.0):
    """Turn zero-thickness boxes into the thinnest solid a player can stand on.

    面投影会为贴片模型产出平面：低=高。平面上没有体积，`apply_collision.boxes_are_sane` 也拒收
    （要求 0 <= low < high <= 16），于是工件生成得出来、落地脚本却拒绝——这是工具内部的自相矛盾。
    这里按 res 的一格（默认 1/16）把它撑开：贴边的向里撑，悬空的向两边各撑半格。
    """
    size = float(res)
    thin = float(minimum) / size if float(minimum) >= 1 else float(minimum)
    out = []
    for box in boxes:
        edges = [float(value) for value in box]
        for axis in range(3):
            low, high = edges[axis], edges[axis + 3]
            if high - low > 1e-9:
                continue
            if low <= 1e-9:
                edges[axis], edges[axis + 3] = 0.0, thin
            elif low >= size - 1e-9:
                edges[axis], edges[axis + 3] = size - thin, size
            else:
                edges[axis], edges[axis + 3] = low - thin / 2, high + thin / 2
        out.append(tuple(round(min(max(value, 0.0), size), 6) for value in edges))
    return out


def solve_zero_exposure(cubes, res=16, seg_count=6, source=None):
    """默认求解: 基于纹理覆盖检测, 只对实际渲染结构做体素化生成碰撞箱。

    思路 (纹理覆盖驱动):
      - 从 bbmodel 源读内嵌纹理图 (Pillow)
      - VoxelGrid.mark_cube 用面覆盖率判定: 高覆盖=实心(建薄壳/实心), 低覆盖=镂空(空气)
      - 这样"只画部分纹理/局部透明"的 cube 不再按 AABB 全填, 消除空气暴露

    返回 (boxes, air%, box_count)。
    """
    from engine.collision.generate import VoxelGrid, compress_voxels, dedupe_boxes

    # 加载纹理图 (Pillow) 供面覆盖检测
    tex_img, tex_w, tex_h = None, 0, 0
    if source:
        try:
            from engine.collision.face_coverage import load_texture_from_bbmodel
            tex_img, tex_w, tex_h = load_texture_from_bbmodel(source)
        except Exception:
            tex_img, tex_w, tex_h = None, 0, 0

    # 排除斜体 + 跨格(屋脊等 x/z 超出16的横杆单独处理), 其余按"面投影生成box"
    from engine.collision.face_coverage import face_pair_boxes, load_texture_from_bbmodel
    boxes = []
    for c in cubes:
        ang = max(abs(a) for a in c['rotation']['angles']) % 180 if c.get('rotation') else 0
        if c.get('rotation') and ang not in (0, 90):
            continue  # 斜体: 不参与碰撞
        a = cube_aabb(c)
        if (a[3]-a[0]) >= 16 or (a[5]-a[2]) >= 16 or (a[4]-a[1]) >= 16:
            # 跨格/超高(如屋脊 x-1~17): 保留 AABB (跨格不适合面投影)
            boxes.append(a)
            continue
        cands = [b for b in face_pair_boxes(c, tex_img, tex_w, tex_h) if b]
        if cands:
            boxes.extend(cands)
        else:
            boxes.append(a)   # 兜底: 面投影失败用 AABB
    boxes = give_planes_thickness(dedupe_boxes(boxes, res), res)
    # 空气暴露率: 用体素化真几何 vs box 覆盖
    vg = VoxelGrid(res, tex_img=tex_img, tex_size=(tex_w, tex_h))
    grid, origin, (w, h, d) = vg.build_grid_np(cubes)
    air = calc_air(grid, origin, w, h, d, res, boxes)
    return boxes, air, len(boxes)



def _box_vol(boxes, res, origin):
    """box 列表的总体积(体素)。(遗留函数, 保留兼容)"""
    total = 0
    for b in boxes:
        x0 = int(b[0] * res - origin[0]); y0 = int(b[1] * res - origin[1]); z0 = int(b[2] * res - origin[2])
        x1 = int(b[3] * res - origin[0]); y1 = int(b[4] * res - origin[1]); z1 = int(b[5] * res - origin[2])
        total += max(0, x1 - x0) * max(0, y1 - y0) * max(0, z1 - z0)
    return total


