#!/usr/bin/env python3
"""哪些多变体方块的名字还是机器写法（pose=wall_stack），哪些已经是项目自己的话。

变体分组是引擎的事（形状相同就是一行），念起来叫什么不是：它在
artwork/index/variant_labels.json 里，一个方块一条规则。这个报表就是"还欠哪些条目"的账本，
新增资产时让它冒出来，而不是等美术在列表里看见 pose=wall_stack。

Usage:
  python -m mcmodel label-coverage [--json]
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))


import argparse
import json
import sys
from pathlib import Path

from engine import mesh as block_mesh
from engine import project as project_paths
from engine import variant_labels


def rows() -> list[dict]:
    specs = variant_labels.specs(project_paths.ROOT)
    index_path = project_paths.ROOT / "build" / "index" / "blocks.json"
    if index_path.is_file():
        blocks = [entry["id"] for entry in json.loads(index_path.read_text(encoding="utf-8"))["blocks"]]
    else:
        blocks = sorted(specs)
    out = []
    for name in blocks:
        groups = block_mesh.shape_variants(name)
        if len(groups) <= 1:
            continue
        labels = [group.get("label") or "" for group in groups]
        machine = sum(1 for label in labels if "=" in label)
        out.append({"block": name, "groups": len(groups), "machine": machine,
                    "spec": name in specs, "labels": labels[:4]})
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    table = rows()
    if args.json:
        print(json.dumps(table, ensure_ascii=False, indent=2))
        return 0
    specced = [row for row in table if row["spec"]]
    machine_only = [row for row in table if row["machine"] == row["groups"]]
    print(f"多变体方块 {len(table)} 个：有名字规则 {len(specced)}，仍全用机器写法 {len(machine_only)}")
    for row in machine_only:
        print(f"  {row['block']:<26} {row['groups']:>3} 组   {row['labels'][0] if row['labels'] else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
