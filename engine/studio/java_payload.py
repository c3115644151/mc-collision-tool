"""Where a block shape code lives in Java, for the studio inspector and the diff table."""
from __future__ import annotations

import json
import re
from pathlib import Path

from engine import project as project_paths
from engine.studio.index import shipped_shapes
from engine.studio.payload import index_blocks


def java_payload(name: str) -> dict:
    """Where this block's collision shape lives in Java: file, line, and the constant names.

    "The tuning is not in the block class" is only useful if the reader can get there; this finds
    the declarations the shape comes from (a constants block, a SHAPES array, a shapeFor switch).
    Read-only: it reports lines, it never edits them.
    """
    entry = index_blocks().get(name) or {}
    shape = shipped_shapes().get(name) or {}
    klass = shape.get("class") or entry.get("class")
    result = {"name": name, "class": klass, "file": None, "lines": []}
    if not klass:
        return result
    source_root = project_paths.ROOT / "src/main/java"
    path = None
    for candidate in source_root.rglob(f"{klass}.java"):
        path = candidate
        break
    if path is None:
        return result
    result["file"] = str(path.relative_to(project_paths.ROOT)).replace("\\", "/")
    patterns = (
        ("constant", re.compile(r"\b(?:private|public|protected)?\s*static\s+final\s+VoxelShape\s+(\w+)")),
        ("array", re.compile(r"\bVoxelShape\[\]\s+(\w+)")),
        ("switch", re.compile(r"shapeFor\s*\(|switch\s*\(\s*state\.getValue")),
    )
    # 形状常常不住在方块类里：*CollisionShapes.java 才是常量表（公告栏、挂件、细高件都是这样）。
    base = klass[:-len("Block")] if klass.endswith("Block") else klass
    sources = [path] + sorted(p for p in source_root.rglob(f"{base}*Shapes.java"))
    seen = set()
    for source in sources:
        for number, text in enumerate(source.read_text(encoding="utf-8").splitlines(), start=1):
            for kind, pattern in patterns:
                match = pattern.search(text)
                if not match:
                    continue
                label = match.group(1) if match.groups() else "shapeFor"
                key = (source.name, number)
                if key in seen:
                    break
                seen.add(key)
                result["lines"].append({
                    "file": str(source.relative_to(project_paths.ROOT)).replace("\\", "/"),
                    "line": number, "kind": kind, "name": label, "text": text.strip()[:120]})
                break
    return result
