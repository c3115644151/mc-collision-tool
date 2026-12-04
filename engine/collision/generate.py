#!/usr/bin/env python3
"""
碰撞箱生成器 - 从 BlockBench 模型生成 Java VoxelShape 代码。

算法:
1. 体素化: 把每个 cube 占据的体素标记进三维数组
2. 合并: 贪心合并相邻体素成 axis-aligned box
3. 输出: Shapes.or(box(x1,y1,z1,x2,y2,z2), ...) 的 Java 代码

纯几何路径: 碰撞箱 = 模型 cube 几何的体素化 + 合并。
不处理纹理镂空 (视觉缺口由美术在 BlockBench 里拆几何表达)。

用法:
    python generate.py <模型文件> [--resolution 16] [--exclude 名称1,名称2] [--prefix 前缀]
"""
import argparse
import math

import numpy as np

from engine.collision.parse_model import load_cubes, cube_aabb


class VoxelGrid:
    """体素网格: 每个 cube 占据的轴对齐体素"""

    def __init__(self, resolution=16, tex_img=None, tex_size=(0,0)):
        self.res = resolution          # 每单位体素数
        self.voxel_size = 1.0 / resolution
        self.shell_thickness = 1.0 / resolution  # 面壳厚度(默认1/16格)
        self.tex_img = tex_img        # 纹理图 (RGBA), 用于面覆盖率检测
        self.tex_w, self.tex_h = tex_size
        # alpha 通道预先摊平成数组：逐体素重建时每点一次 getpixel 的代价是 0.1 ms 级，
        # 十格模型 10 万体素就是几分钟（十格件 build_grid 实测 60.2 s）。
        self.tex_alpha = (np.asarray(tex_img.convert("RGBA"), dtype=np.uint8)[:, :, 3]
                          if tex_img is not None else None)

    def _face_solid(self, cube, face):
        """该面实心占比 (读纹理). 无纹理图则退回 tex 引用判断."""
        if self.tex_img is not None:
            from engine.collision.face_coverage import face_solid_ratio
            return face_solid_ratio(cube, face, self.tex_img, self.tex_w, self.tex_h)
        from engine.collision.parse_model import has_face_texture
        return 1.0 if has_face_texture(cube, face) else 0.0

    def mark_cube(self, cube, grid, ox, oy, oz, w, h, d):
        """把一个 cube 占据的体素标记进 grid。
        对旋转 cube 用逆旋转+中心点采样判断体素是否真在旋转体内(细粒度斜切面)。
        对面壳/局部镂空 cube(某面覆盖率低)只在该实心方向建薄壳碰撞。"""
        x0, y0, z0, x1, y1, z1 = cube_aabb(cube)
        vx0 = max(0, int(round(x0 * self.res)) - ox)
        vy0 = max(0, int(round(y0 * self.res)) - oy)
        vz0 = max(0, int(round(z0 * self.res)) - oz)
        vx1 = min(w, int(round(x1 * self.res)) - ox)
        vy1 = min(h, int(round(y1 * self.res)) - oy)
        vz1 = min(d, int(round(z1 * self.res)) - oz)

        rot = cube.get('rotation')
        # 面壳识别: 某面覆盖率低(镂空/局部空气) → 只建实心方向薄壳
        from engine.collision.parse_model import is_hollow_cube
        # 用纹理覆盖率判断是否面壳(替代只看tex引用)
        solid_low = [f for f in ('north','east','south','west','up','down') if self._face_solid(cube, f) < 0.5]
        is_hollow = is_hollow_cube(cube) or len(solid_low) >= 2
        # 局部镂空面: 该面覆盖率在 (0,1) 之间(不是全实心也不是全空) → 需逐体素重建
        has_partial = any(0.0 < self._face_solid(cube, f) < 1.0
                          for f in ('north','east','south','west','up','down'))
        if is_hollow and rot is None:
            self._mark_hollow(cube, grid, ox, oy, oz, w, h, d, vx0, vy0, vz0, vx1, vy1, vz1)
            return
        if rot is None and self.tex_img is not None and has_partial:
            # 有局部镂空面(如箱盖楔形) → 按"对面相交+UV映射"逐体素重建
            from engine.collision.face_coverage import rebuild_voxels_from_texture
            rebuild_voxels_from_texture(cube, self.tex_img, self.tex_w, self.tex_h,
                                        grid, ox, oy, oz, w, h, d, self.res)
            return
        if rot is None:
            # 非旋转实心: 快路径
            for x in range(vx0, vx1):
                for y in range(vy0, vy1):
                    for z in range(vz0, vz1):
                        grid[x][y][z] = True
            return

        # 旋转: 细粒度采样。每个体素中心逆旋转后判断是否在 from/to 内
        # 体素中心在模型坐标
        from engine.collision.parse_model import inverse_rotate_point
        origin = rot['origin']
        frm = cube['from']
        to = cube['to']
        f_min = (min(frm[0], to[0]), min(frm[1], to[1]), min(frm[2], to[2]))
        f_max = (max(frm[0], to[0]), max(frm[1], to[1]), max(frm[2], to[2]))
        for x in range(vx0, vx1):
            for y in range(vy0, vy1):
                for z in range(vz0, vz1):
                    # 体素中心模型坐标
                    mx = (x + ox + 0.5) / self.res
                    my = (y + oy + 0.5) / self.res
                    mz = (z + oz + 0.5) / self.res
                    # 逆旋转到立方体局部坐标系
                    lp = inverse_rotate_point([mx, my, mz], rot['angles'], origin)
                    if (f_min[0] <= lp[0] <= f_max[0] and
                            f_min[1] <= lp[1] <= f_max[1] and
                            f_min[2] <= lp[2] <= f_max[2]):
                        grid[x][y][z] = True

    def _mark_hollow(self, cube, grid, ox, oy, oz, w, h, d, vx0, vy0, vz0, vx1, vy1, vz1):
        """面壳 cube: 只在实心程度高的面方向建薄壳碰撞, 其余镂空。
        用纹理覆盖率(face_solid)判定哪些面真正渲染, 而非仅 tex 引用。"""
        x0, y0, z0, x1, y1, z1 = cube_aabb(cube)
        thick = self.shell_thickness
        shells = []
        # 各面实心判定 (覆盖率>=0.5 = 该面渲染, 建薄壳; 否则镂空)
        def is_solid(face):
            return self._face_solid(cube, face) >= 0.5
        # up/down: y 方向
        if is_solid('up'):
            shells.append((x0, y1 - thick, z0, x1, y1, z1))
        if is_solid('down'):
            shells.append((x0, y0, z0, x1, y0 + thick, z1))
        # north/south: z 方向
        if is_solid('north'):
            shells.append((x0, y0, z0, x1, y1, z0 + thick))
        if is_solid('south'):
            shells.append((x0, y0, z1 - thick, x1, y1, z1))
        # east/west: x 方向
        if is_solid('east'):
            shells.append((x1 - thick, y0, z0, x1, y1, z1))
        if is_solid('west'):
            shells.append((x0, y0, z0, x0 + thick, y1, z1))

        for sh in shells:
            sx0, sy0, sz0, sx1, sy1, sz1 = sh
            svx0 = max(0, int(round(sx0 * self.res)) - ox)
            svy0 = max(0, int(round(sy0 * self.res)) - oy)
            svz0 = max(0, int(round(sz0 * self.res)) - oz)
            svx1 = min(w, int(round(sx1 * self.res)) - ox)
            svy1 = min(h, int(round(sy1 * self.res)) - oy)
            svz1 = min(d, int(round(sz1 * self.res)) - oz)
            for x in range(svx0, svx1):
                for y in range(svy0, svy1):
                    for z in range(svz0, svz1):
                        grid[x][y][z] = True

    def build_grid(self, cubes):
        """返回 (grid, origin, dims)。grid 是 list-of-lists：下游按 grid[x][y][z] 读写。"""
        grid, origin, dims = self.build_grid_np(cubes)
        return grid.tolist(), origin, dims

    # ------------------------------------------------------------------ 数组路径
    # 逐体素 Python 循环是本模块唯一的性能瓶颈：十格模型 10 万体素，一次 build_grid 要 60 s
    # （十格件实测）。同样的判定按"每个 cube 一次数组切片"写，结果不变、时间降两个量级。
    FACES = ("up", "down", "north", "south", "east", "west")

    def build_grid_np(self, cubes):
        bx0, by0, bz0 = 1e9, 1e9, 1e9
        bx1, by1, bz1 = -1e9, -1e9, -1e9
        for cube in cubes:
            x0, y0, z0, x1, y1, z1 = cube_aabb(cube)
            bx0 = min(bx0, x0); by0 = min(by0, y0); bz0 = min(bz0, z0)
            bx1 = max(bx1, x1); by1 = max(by1, y1); bz1 = max(bz1, z1)
        ox = int(bx0 * self.res)
        oy = int(by0 * self.res)
        oz = int(bz0 * self.res)
        # 容忍零宽薄元素 (如 z1==z0 的平面装饰): clamp 到最小 1
        w = max(1, int(bx1 * self.res) - ox)
        h = max(1, int(by1 * self.res) - oy)
        d = max(1, int(bz1 * self.res) - oz)
        grid = np.zeros((w, h, d), dtype=bool)
        for cube in cubes:
            self.mark_cube_np(cube, grid, ox, oy, oz)
        return grid, (ox, oy, oz), (w, h, d)

    def mark_cube_np(self, cube, grid, ox, oy, oz):
        from engine.collision.parse_model import is_hollow_cube

        x0, y0, z0, x1, y1, z1 = cube_aabb(cube)
        vx0 = max(0, int(round(x0 * self.res)) - ox)
        vy0 = max(0, int(round(y0 * self.res)) - oy)
        vz0 = max(0, int(round(z0 * self.res)) - oz)
        vx1 = min(grid.shape[0], int(round(x1 * self.res)) - ox)
        vy1 = min(grid.shape[1], int(round(y1 * self.res)) - oy)
        vz1 = min(grid.shape[2], int(round(z1 * self.res)) - oz)
        if vx1 <= vx0 or vy1 <= vy0 or vz1 <= vz0:
            return

        ratios = {face: self._face_solid(cube, face) for face in self.FACES}
        hollow = is_hollow_cube(cube) or len([f for f in self.FACES if ratios[f] < 0.5]) >= 2
        partial = any(0.0 < ratios[face] < 1.0 for face in self.FACES)
        rot = cube.get("rotation")

        if hollow and rot is None:
            self._mark_hollow_np(cube, grid, ox, oy, oz, ratios)
        elif rot is None and self.tex_alpha is not None and partial:
            grid[vx0:vx1, vy0:vy1, vz0:vz1] |= self._partial_mask(
                cube, vx0, vx1, vy0, vy1, vz0, vz1, ox, oy, oz)
        elif rot is None:
            grid[vx0:vx1, vy0:vy1, vz0:vz1] = True
        else:
            grid[vx0:vx1, vy0:vy1, vz0:vz1] |= self._rotated_mask(
                cube, vx0, vx1, vy0, vy1, vz0, vz1, ox, oy, oz)

    def _fill(self, grid, ox, oy, oz, x0, y0, z0, x1, y1, z1):
        vx0 = max(0, int(round(x0 * self.res)) - ox)
        vy0 = max(0, int(round(y0 * self.res)) - oy)
        vz0 = max(0, int(round(z0 * self.res)) - oz)
        vx1 = min(grid.shape[0], int(round(x1 * self.res)) - ox)
        vy1 = min(grid.shape[1], int(round(y1 * self.res)) - oy)
        vz1 = min(grid.shape[2], int(round(z1 * self.res)) - oz)
        if vx1 > vx0 and vy1 > vy0 and vz1 > vz0:
            grid[vx0:vx1, vy0:vy1, vz0:vz1] = True

    def _mark_hollow_np(self, cube, grid, ox, oy, oz, ratios):
        """面壳 cube：只在实心面方向建薄壳，其余镂空（与逐体素版同一组薄壳）。"""
        x0, y0, z0, x1, y1, z1 = cube_aabb(cube)
        thick = self.shell_thickness
        shells = []
        if ratios["up"] >= 0.5:
            shells.append((x0, y1 - thick, z0, x1, y1, z1))
        if ratios["down"] >= 0.5:
            shells.append((x0, y0, z0, x1, y0 + thick, z1))
        if ratios["north"] >= 0.5:
            shells.append((x0, y0, z0, x1, y1, z0 + thick))
        if ratios["south"] >= 0.5:
            shells.append((x0, y0, z1 - thick, x1, y1, z1))
        if ratios["east"] >= 0.5:
            shells.append((x1 - thick, y0, z0, x1, y1, z1))
        if ratios["west"] >= 0.5:
            shells.append((x0, y0, z0, x0 + thick, y1, z1))
        for shell in shells:
            self._fill(grid, ox, oy, oz, *shell)

    def _partial_mask(self, cube, vx0, vx1, vy0, vy1, vz0, vz1, ox, oy, oz):
        """对面相交 + MC 标准 UV 映射：与 rebuild_voxels_from_texture 同一条公式，按面取数组。"""
        x0, y0, z0, x1, y1, z1 = cube_aabb(cube)
        mx = (np.arange(vx0, vx1) + ox + 0.5) / self.res
        my = (np.arange(vy0, vy1) + oy + 0.5) / self.res
        mz = (np.arange(vz0, vz1) + oz + 0.5) / self.res

        # 逐体素版对每个面都把 mx 当 u、my 当 v（east/west 的 u 轴其实是 z，这里照旧），
        # 于是"该体素是否实心"只随 (mx, my) 变化——这一点必须原样保留：改了它就是换输出。
        mx2 = mx[:, None]
        my2 = my[None, :]

        def sample(face):
            fd = (cube.get("faces") or {}).get(face)
            uv = fd.get("uv") if fd else None
            if not uv or len(uv) != 4:
                return None
            umin, umax = min(uv[0], uv[2]), max(uv[0], uv[2])
            vmin, vmax = min(uv[1], uv[3]), max(uv[1], uv[3])
            if face in ("up", "down"):
                au, av = (x0, x1), (z0, z1)
            elif face in ("north", "south"):
                au, av = (x0, x1), (y0, y1)
            else:
                au, av = (z0, z1), (y0, y1)
            pu = (mx2 - au[0]) / (au[1] - au[0]) if au[1] > au[0] else np.zeros_like(mx2)
            pv = (my2 - av[0]) / (av[1] - av[0]) if av[1] > av[0] else np.zeros_like(my2)
            pu, pv = np.broadcast_arrays(pu, pv)
            px = np.trunc(umin + pu * (umax - umin)).astype(int)
            py = np.trunc(vmin + pv * (vmax - vmin)).astype(int)
            np.clip(px, 0, self.tex_w - 1, out=px)
            np.clip(py, 0, self.tex_h - 1, out=py)
            return self.tex_alpha[py, px] >= 25

        def either(one, other):
            if one is None:
                return other
            if other is None:
                return one
            return one | other

        along_x = either(sample("east"), sample("west"))
        along_y = either(sample("up"), sample("down"))
        along_z = either(sample("north"), sample("south"))
        if along_x is None or along_y is None or along_z is None:
            return np.zeros((len(mx), len(my), len(mz)), dtype=bool)
        # 三个方向的判定都只是 (mx, my) 的函数，沿 z 展开即可。
        return np.repeat((along_x & along_y & along_z)[:, :, None], len(mz), axis=2)

    def _rotated_mask(self, cube, vx0, vx1, vy0, vy1, vz0, vz1, ox, oy, oz):
        """旋转 cube：体素中心逆旋转后判断是否落在 from/to 内（与逐体素版同一组运算）。"""
        rot = cube["rotation"]
        angles = rot["angles"]
        origin = rot["origin"]
        frm, to = cube["from"], cube["to"]
        low = (min(frm[0], to[0]), min(frm[1], to[1]), min(frm[2], to[2]))
        high = (max(frm[0], to[0]), max(frm[1], to[1]), max(frm[2], to[2]))

        x = ((np.arange(vx0, vx1) + ox + 0.5) / self.res - origin[0])[:, None, None]
        y = ((np.arange(vy0, vy1) + oy + 0.5) / self.res - origin[1])[None, :, None]
        z = ((np.arange(vz0, vz1) + oz + 0.5) / self.res - origin[2])[None, None, :]
        x, y, z = (np.broadcast_arrays(x, y, z))

        rx, ry, rz = (math.radians(value) for value in angles)
        # 逆旋转与 inverse_rotate_point 同序：先 -Z，再 -Y，最后 -X。
        x, y = x * math.cos(-rz) - y * math.sin(-rz), x * math.sin(-rz) + y * math.cos(-rz)
        x, z = x * math.cos(-ry) + z * math.sin(-ry), -x * math.sin(-ry) + z * math.cos(-ry)
        y, z = y * math.cos(-rx) - z * math.sin(-rx), y * math.sin(-rx) + z * math.cos(-rx)
        x = x + origin[0]; y = y + origin[1]; z = z + origin[2]
        return ((low[0] <= x) & (x <= high[0]) & (low[1] <= y) & (y <= high[1])
                & (low[2] <= z) & (z <= high[2]))


def compress_voxels(grid, origin, w, h, d, res):
    """把占据体素合并成 axis-aligned box 列表，返回 [(x0,y0,z0,x1,y1,z1)] 模型坐标"""
    # 同样的贪婪顺序，但"这一格还空着吗"和"下一片能扩吗"交给数组切片判断：
    # 逐体素 push 在十格模型上是几十秒（多格件 fast 路径实测 38.5 s）。
    occ = np.asarray(grid, dtype=bool)
    if occ.shape != (w, h, d):
        occ = occ.reshape(w, h, d)
    occ = occ.copy()          # 就地消费，等价于原来的 visited 标记

    # 整块实心是常见情况（箱体、门板），而贪婪遍历是 O(w·h) 次列扫描：
    # 家具在 res 16、跨格 30 单位时单块能有 480×512 列，光扫一遍就 7 s。
    # 全真时贪婪答案唯一（一个盒子），直接给出来，结果与遍历一致。
    if occ.all():
        return [((origin[0]) / res, (origin[1]) / res, (origin[2]) / res,
                 (w + origin[0]) / res, (h + origin[1]) / res, (d + origin[2]) / res)]
    boxes = []

    for x in range(w):
        for y in range(h):
            z = 0
            while z < d:
                if not occ[x, y, z]:
                    z += 1
                    continue
                # 找连续 z 段
                z2 = z
                while z2 < d and occ[x, y, z2]:
                    z2 += 1
                # 尝试沿 x 扩展 (贪婪)
                x_ext = 0
                while x + x_ext + 1 < w and occ[x + x_ext + 1, y, z:z2].all():
                    x_ext += 1
                # 尝试沿 y 扩展
                y_ext = 0
                while y + y_ext + 1 < h and occ[x:x + x_ext + 1, y + y_ext + 1, z:z2].all():
                    y_ext += 1
                # 消费这一块 (原实现逐个标 visited)
                occ[x:x + x_ext + 1, y:y + y_ext + 1, z:z2] = False
                # 转回模型坐标
                bx0 = (x + origin[0]) / res
                by0 = (y + origin[1]) / res
                bz0 = (z + origin[2]) / res
                bx1 = (x + x_ext + 1 + origin[0]) / res
                by1 = (y + y_ext + 1 + origin[1]) / res
                bz1 = (z2 + origin[2]) / res
                boxes.append((bx0, by0, bz0, bx1, by1, bz1))
                z = z2
    return boxes


def to_java(boxes, normalize=True):
    """生成 Java Shapes.or(box(...)) 代码。
    normalize=True: 坐标 ÷16 归一化到 0~1 (Shapes.box 需要)。
    normalize=False: 原始模型坐标 (0~16)。"""
    lines = []
    if not boxes:
        return "Shapes.empty()"
    lines.append("Shapes.or(")
    for i, b in enumerate(boxes):
        if normalize:
            x0, y0, z0, x1, y1, z1 = [v / 16.0 for v in b]
        else:
            x0, y0, z0, x1, y1, z1 = b
        comma = "," if i < len(boxes) - 1 else ""
        lines.append(f"        Shapes.box({x0:.4f}, {y0:.4f}, {z0:.4f}, {x1:.4f}, {y1:.4f}, {z1:.4f}){comma}")
    lines.append(")")
    return "\n".join(lines)


def format_boxlist(boxes):
    """生成 box 列表 (便于人工审阅)"""
    out = []
    for i, b in enumerate(boxes):
        x0, y0, z0, x1, y1, z1 = b
        out.append(f"  [{i}] box({x0:.1f}, {y0:.1f}, {z0:.1f}, {x1:.1f}, {y1:.1f}, {z1:.1f})")
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser(description='生成碰撞箱 Java 代码 (纯几何路径)')
    parser.add_argument('model', help='bbmodel 或 model JSON 路径')
    parser.add_argument('--resolution', type=int, default=16, help='每单位体素数 (默认16=精确到0.0625格)')
    parser.add_argument('--exclude', default='', help='排除的 cube 名称, 逗号分隔')
    parser.add_argument('--prefix', default='', help='排除名称前缀 (如 noCollision_)')
    args = parser.parse_args()

    cubes = load_cubes(args.model)
    if args.exclude or args.prefix:
        ex = set(n.strip() for n in args.exclude.split(',') if n.strip())
        before = len(cubes)
        cubes = [c for c in cubes if c['name'] not in ex and not (args.prefix and c['name'].startswith(args.prefix))]
        print(f"过滤: {before} -> {len(cubes)} 个 cube")

    vg = VoxelGrid(args.resolution)
    grid, origin, (w, h, d) = vg.build_grid(cubes)
    boxes = compress_voxels(grid, origin, w, h, d, args.resolution)

    print(f"\n=== 体素化结果 ===")
    print(f"体素网格: {w}x{h}x{d} ({w*h*d} voxels, res={args.resolution})")
    print(f"合并后: {len(boxes)} 个 box")
    print(f"\n=== box 列表 ===")
    print(format_boxlist(boxes))
    print(f"\n=== Java 代码 ===")
    print(to_java(boxes))


if __name__ == '__main__':
    main()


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
