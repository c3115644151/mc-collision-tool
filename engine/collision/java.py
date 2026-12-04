"""box 列表到 Java VoxelShape 代码，以及单模型的命令行入口。"""
from __future__ import annotations

import argparse

from engine.collision.parse_model import load_cubes
from engine.collision.voxel import VoxelGrid, compress_voxels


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
