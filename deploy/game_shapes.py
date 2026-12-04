#!/usr/bin/env python3
"""Read the collision shapes the mod already ships in Java.

The studio's first question about a block should be "what does the game think its hitbox is",
not "let us solve one". Minecraft keeps that answer in VoxelShape constants inside the block
class, so this reads those constants straight from source: the blocks registry gives id -> class,
audit_java_shapes gives the boxes.

A class can declare several shapes (one per state, or one per cell of a multiblock). The index
reports the union and how many fields it came from; a block whose shape is computed in a method
rather than a constant is flagged dynamic so the studio can say so instead of pretending.
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))


import json
import re
import sys
from pathlib import Path

from engine import project as project_paths

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS.parent / "collision"))
from engine.collision import audit_java_shapes  # noqa: E402

REGISTRATION = re.compile(r'BLOCKS\.registerBlock\(\s*"([a-z0-9_]+)"\s*,\s*([A-Z]\w*)::new')
GENERIC_REGISTRATION = re.compile(r'BLOCKS\.register\(\s*"([a-z0-9_]+)"\s*,\s*\(?\)?\s*->\s*new\s+([A-Z]\w*)')
METHOD_SHAPE = re.compile(r'VoxelShape\s+(\w+)\s*\([^)]*\)\s*\{')


def block_classes() -> dict[str, str]:
    """block id -> simple class name, straight out of the registry."""
    registry = project_paths.java_source("blocks")
    if registry is None:
        return {}
    source = registry.read_text(encoding="utf-8")
    out: dict[str, str] = {}
    for match in REGISTRATION.finditer(source):
        out[match.group(1)] = match.group(2)
    for match in GENERIC_REGISTRATION.finditer(source):
        out.setdefault(match.group(1), match.group(2))
    return out


def _normalise(source: str) -> str:
    """Strip Java's double/float suffixes: 7.000000D is a number Python's parser rejects."""
    return re.sub(r"(?<=[\d.])[dDfF]\b", "", source)


def _union(boxes: list[tuple[float, ...]]) -> list[list[float]]:
    seen, out = set(), []
    for box in boxes:
        key = tuple(round(v, 4) for v in box)
        if key in seen:
            continue
        seen.add(key)
        out.append([float(v) for v in box])
    return out


CASE_ARM = re.compile(r"case\s+(\d+)\s*->\s*(.+?)(?=case\s+\d+\s*->|default\s*->|;\s*\}|\}\s*$)", re.S)
COLLISION_METHOD = re.compile(r"static\s+VoxelShape\s+(?:collisionFor|selectionFor)\s*\([^)]*\)\s*\{")


def _method_body(source: str, start: int) -> str:
    depth, index = 1, start
    while index < len(source) and depth:
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
        index += 1
    return source[start:index]


def layer_boxes(source: str) -> list[list[list[float]]] | None:
    """Per-case boxes from collisionFor/selectionFor, one list per LAYER case number.

    These classes answer with a switch over the LAYER property: case 0 is the bottom cell, case 1
    the one above it. That is exactly the cell key the solver writes, so reading it keeps the
    studio's boxes in the same space as the game's own hitbox.
    """
    source = _normalise(source)
    reader = audit_java_shapes.ShapeFieldReader(source)
    for match in COLLISION_METHOD.finditer(source):
        body = _method_body(source, match.end())
        arms = {int(m.group(1)): " ".join(m.group(2).split()) for m in CASE_ARM.finditer(body)}
        if not arms:
            continue
        layers: list[list[list[float]]] = []
        ok = False
        for index in range(max(arms) + 1):
            expression = arms.get(index)
            if expression is None:
                layers.append([])
                continue
            expression = expression.replace("combine(", "Shapes.or(").rstrip(" ;}")
            try:
                boxes = reader._expression(expression)
            except audit_java_shapes.ShapeParseError:
                layers.append([])
                continue
            ok = True
            layers.append(_union(boxes))
        if ok:
            return layers
    return None


def shape_for(block_class: str) -> dict | None:
    path = next((project_paths.ROOT / "src/main/java").rglob(f"{block_class}.java"), None)
    if path is None or not path.is_file():
        return None
    source = path.read_text(encoding="utf-8")
    helpers = []
    for reference in re.finditer(r"(\w+CollisionShapes)\.", source):
        helper_path = path.parent / f"{reference.group(1)}.java"
        if helper_path.is_file() and helper_path not in helpers:
            helpers.append(helper_path)
    for helper in helpers:
        layers = layer_boxes(helper.read_text(encoding="utf-8"))
        if layers:
            return {"layers": layers, "fields": [], "failed": [], "dynamic": True,
                    "approx": False, "default": False, "unresolved": False,
                    "boxes": _union([tuple(b) for layer in layers for b in layer])}
    source = _normalise(source)
    reader = audit_java_shapes.ShapeFieldReader(source)
    names = [match.group(1) for match in audit_java_shapes.FIELD_RE.finditer(source)]
    boxes: list[tuple[float, ...]] = []
    parsed, failed = [], []
    for name in names:
        try:
            boxes.extend(reader.shape(name))
            parsed.append(name)
        except audit_java_shapes.ShapeParseError:
            failed.append(name)
    dynamic = bool(METHOD_SHAPE.search(source))
    if not boxes:
        # No constant to read: take every literal box the class mentions and mark it approximate.
        for match in re.finditer(r"(Shapes\.box|Block\.box)\(([^)]*)\)", source):
            scale = 16.0 if match.group(1) == "Shapes.box" else 1.0
            try:
                values = [audit_java_shapes._number(part) * scale for part in audit_java_shapes._split_args(match.group(2))]
            except audit_java_shapes.ShapeParseError:
                continue
            if len(values) == 6:
                boxes.append(tuple(values))
        if boxes:
            return {"boxes": _union(list(boxes)), "fields": [], "failed": [], "dynamic": dynamic,
                    "approx": True, "default": False, "unresolved": False}
        if dynamic:
            # A getShape() we cannot read: do not pretend a full cube is the answer.
            return {"boxes": [], "fields": [], "failed": [], "dynamic": True,
                    "approx": False, "default": False, "unresolved": True}
        # No override at all: the game gives it the full-cube shape.
        return {"boxes": [[0.0, 0.0, 0.0, 16.0, 16.0, 16.0]], "fields": [], "failed": [], "dynamic": False,
                "approx": False, "default": True, "unresolved": False}
    return {"boxes": _union(boxes), "fields": parsed, "failed": failed, "dynamic": dynamic,
            "approx": False, "default": False, "unresolved": False}


def normalise_state(key: str | None) -> str:
    """Prop pairs sorted, so "pose=open,facing=north" matches "facing=north,pose=open".

    Java dumps the key in the block's property order, the studio's override keys come from the
    blockstate json: same pairs, not always the same order.
    """
    parts = [part.strip() for part in (key or "").split(",") if part.strip()]
    return ",".join(sorted(parts))


def _variants(entry: dict) -> dict[str, list]:
    """State -> boxes, from either the table form or the older inline form.

    The table exists because the dump used to stop at 32 states per block: every tall or wide piece
    and book stack then had no per-state hitbox at all, and the studio showed the default box for
    states that are visibly another shape. "shapes" is the deduped table, "variants" indexes it.
    """
    table = entry.get("shapes") or []
    out: dict[str, list] = {}
    for key, value in (entry.get("variants") or {}).items():
        if isinstance(value, int) or (isinstance(value, str) and value.isdigit()):
            index = int(value)
            if 0 <= index < len(table):
                out[normalise_state(key)] = [list(box) for box in table[index]]
            continue
        if isinstance(value, list):
            out[normalise_state(key)] = [list(box) for box in value]
    return out

def from_runtime(path: Path) -> dict[str, dict]:
    """Fold a dump written by the in-game ShapeDump test (see src/.../test/ShapeDump.java).

    That dump is the game's own answer, so it wins over anything read out of source. Keys arrive
    namespaced ("<namespace>:<id>"); the studio keys on the plain block id.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[str, dict] = {}
    for key, entry in (data.get("blocks") or {}).items():
        block_id = key.split(":", 1)[1] if ":" in key else key
        namespace = key.split(":", 1)[0] if ":" in key else ""
        layers = entry.get("layers") or {}
        if layers:
            by_index = {int(index): [list(box) for box in boxes] for index, boxes in layers.items()}
            ordered = [[list(box) for box in by_index.get(index, [])] for index in range(max(by_index) + 1)]
            entry_shape = {"namespace": namespace, "layers": ordered,
                           "boxes": _union([tuple(b) for group in ordered for b in group]),
                           "fields": [], "failed": [], "dynamic": True, "approx": False,
                           "default": False, "unresolved": False, "runtime": True}
            variants = _variants(entry)
            if variants:
                entry_shape["variants"] = variants
            out[block_id] = entry_shape
            continue
        boxes = [list(box) for box in entry.get("default") or []]
        # An empty default shape is not "no collision": a fence gate needs a wall, a board needs a
        # post, and their other states do have boxes. Keep the entry so the studio can still find
        # the per-state answer; only mark the default reading as empty.
        empty = not boxes
        variants = _variants(entry)
        shape = {"namespace": namespace, "boxes": _union([tuple(box) for box in boxes]), "layers": [], "fields": [],
                 "failed": [], "dynamic": False, "approx": False, "default": empty,
                 "unresolved": False, "runtime": True}
        if variants:
            shape["variants"] = variants
        out[block_id] = shape
    return out



SUPER_ANCHORS = re.compile(
    r"super\(properties,\s*(-?\d+),\s*(-?\d+),\s*(-?\d+),\s*(-?\d+),\s*(-?\d+),\s*(-?\d+),"
    r"\s*(-?\d+),\s*(-?\d+),\s*(-?\d+)\)")


def anchor_of(klass: str | None) -> list[int] | None:
    """The cell this piece is anchored on (layer, column, row), read from its constructor.

    DecorativeStructureBlock's signature ends with anchorLayer, anchorColumn, anchorRow, and every
    cell offset in the game is measured from that cell: the studio that assumes column 0/row 0 is
the anchor puts every box one row off for a piece whose anchor row is 1) - boxes slid a block
    towards the foot, which reads as "collision is mirrored".
    """
    if not klass:
        return None
    root = project_paths.ROOT / "src/main/java"
    path = next(root.rglob(f"{klass}.java"), None)
    if path is None:
        return None
    match = SUPER_ANCHORS.search(path.read_text(encoding="utf-8"))
    if not match:
        return None
    return [int(match.group(7)), int(match.group(8)), int(match.group(9))]

def collect(runtime_path: Path | None = None) -> dict:
    """Every block the runtime dump knows about, plus the class that owns its shape.

    The dump is the authority on *which* blocks exist: a block registered without a field we can
    map (a fence gate built by another class, an internal helper) still has real hitboxes, and
    leaving it out made the studio fall back to a solved approximation for those blocks. The source
    reading only fills the class name and covers blocks the dump missed.
    """
    blocks: dict[str, dict] = {}
    runtime = from_runtime(runtime_path) if runtime_path and runtime_path.is_file() else {}
    missing = []
    classes = block_classes()
    # 只收本工程的命名空间：dump 里有 2400 多个原版方块，全塞进 shapes.json 只是让它变成 15 MB。
    namespace = project_paths.mod_id()
    for block_id, shape in sorted(runtime.items()):
        if block_id == "__empty__":
            continue
        if namespace and shape.get("namespace") != namespace:
            continue
        anchors = anchor_of(classes.get(block_id))
        blocks[block_id] = shape | {"class": classes.get(block_id), "anchor": anchors}
    for block_id, klass in sorted(classes.items()):
        if block_id in blocks:
            continue
        shape = shape_for(klass)
        if shape is None:
            missing.append(block_id)
            continue
        blocks[block_id] = shape | {"class": klass, "anchor": anchor_of(klass)}
    return {"blocks": blocks, "missing": missing,
            "stats": {"blocks": len(blocks) + len(missing), "withShape": len(blocks),
                      "approx": sum(1 for v in blocks.values() if v["approx"]),
                      "dynamic": sum(1 for v in blocks.values() if v["dynamic"])}}


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=project_paths.ROOT / "build/index/shapes.json")
    parser.add_argument("--runtime", type=Path,
                        default=project_paths.ROOT / "build/index/shapes_runtime.json",
                        help="dump written by the in-game ShapeDump test; wins over source reading")
    parser.add_argument("--include-no-shape", action="store_true",
                        help="also record blocks whose class could not be found (kept out by default)")
    args = parser.parse_args()
    data = collect(args.runtime)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"shapes: {args.out}")
    print("  " + ", ".join(f"{k}={v}" for k, v in data["stats"].items()))
    print("  missing: " + ", ".join(data["missing"][:12]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
