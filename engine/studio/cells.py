"""Cell addressing for multi-cell pieces: which grid cell a box belongs to, and what the drawn cell is."""
from __future__ import annotations

import math

from engine import mesh as block_mesh
from engine.mesh import build_block_mesh, variant_props
from engine.studio.index import shipped_shapes

STACK_LEVELS = {"lower": 0, "bottom": 0, "base": 0, "single": 0,
                "upper": 1, "top": 1}
CELL_AXES = (("layer", "l"), ("column", "c"), ("row", "r"))
FACING_OFFSETS = {
    "north": lambda dx, dz: (dx, dz),
    "south": lambda dx, dz: (-dx, -dz),
    "east": lambda dx, dz: (-dz, dx),
    "west": lambda dx, dz: (dz, -dx),
}
CELL_AXIS = {"layer": 1, "half": 1, "part": 1, "py": 1, "column": 0, "px": 0, "row": 2}
CELL_PROP_NAMES = ("layer", "column", "row", "px", "py")
def without_cell_props(state: str | None) -> str | None:
    """Drop the props that say which cell a state is in, keep the ones that say how it looks.

    "整件" has to draw every cell, so asking for one cell's state and then assembling gives one
    cell (that was the "27 个格子部件，实为 0" bug). The orientation props stay: a multi-cell piece facing
    east is still the whole piece turned a quarter turn.
    """
    if not state:
        return state
    kept = []
    for part in state.split(","):
        key, _, value = part.partition("=")
        if key in CELL_PROP_NAMES:
            continue
        kept.append(part)
    return ",".join(kept) or None
def drawn_cells(name: str, state: str | None, cells: dict) -> dict[str, bool]:
    """Which cells the model actually draws something in.

    A multiblock renders the model from its anchor; the other cells carry collision but show
    nothing. Listing them as ordinary cells invites editing a box nobody can see, so the studio
    needs the difference spelled out.
    """
    offsets = cell_offsets(name, state, cells)
    quads = build_block_mesh(name, without_cell_props(state) if state else state, True,
                             anchor_triple(name)).get("quads") or []
    matrix = _variant_rotation(name, state)
    boxes: dict[str, list[float]] = {}
    for key in cells:
        ox, oy, oz = offsets[key]
        boxes[key] = [ox, oy, oz, ox + 16, oy + 16, oz + 16]
    drawn: dict[str, bool] = {}
    for key, box in boxes.items():
        hit = False
        for quad in quads:
            lo = [min(p[axis] for p in quad["pos"]) for axis in range(3)]
            hi = [max(p[axis] for p in quad["pos"]) for axis in range(3)]
            if all(lo[axis] <= box[axis + 3] and hi[axis] >= box[axis] for axis in range(3)):
                hit = True
                break
        drawn[key] = hit
    return drawn
def cell_offsets(name: str, state: str | None, cells: dict) -> dict[str, list[int]]:
    """Every cell's world offset, in the state's own frame.

    The game measures a cell from the anchor and then turns it with the facing
    (DecorativeStructureBlock.rotateOffset): south is (-dx, -dz), east is (-dz, dx). Computing the
    offset without that turn leaves the boxes of a turned piece half a block off the model, which
    is exactly what the close-up audit reported (turned state gap 6).
    """
    anchor = anchor_triple(name)
    matrix = _variant_rotation(name, state)
    out: dict[str, list[int]] = {}
    for key in cells:
        layer, column, row = (int(v) for v in key.split(","))
        offset = [(column - anchor[1]) * 16, (layer - anchor[0]) * 16, (row - anchor[2]) * 16]
        if matrix is not None:
            turned = block_mesh.apply_matrix([list(r) for r in matrix], [float(v) for v in offset],
                                             [0.0, 0.0, 0.0])
            offset = [int(round(v)) for v in turned]
        out[key] = offset
    return out
def declared_anchor(name: str) -> tuple[int, int, int]:
    """Which cell the piece hangs from, read off the blockstate when Java never declared it.

    A multi-cell piece draws its model only in its anchor cell (px=1): the other cells apply a
    placeholder. Measuring offsets from a zero anchor puts every box half a piece away from the model —
    the boxes look like they belong to the neighbour block.
    """
    data = block_mesh.blockstate(name)
    best = None
    best_extent = 0.0
    for props, value in data.get("variants") or []:
        entries = [(props, value)]
        best, best_extent = _anchor_candidate(name, entries, best, best_extent)
    for props, apply in data.get("multipart") or []:
        entries = [(props, item) for item in (apply if isinstance(apply, list) else [apply])
                   if isinstance(item, dict)]
        best, best_extent = _anchor_candidate(name, entries, best, best_extent)
    return best or (0, 0, 0)
def _anchor_candidate(name: str, entries, best, best_extent):
    for props, value in entries:
        # 只有 px/py 这种"以中间格为基准"的件才需要推导锚点（多格件只在中格画整件）。
        # layer/column/row 的网格件是从第 0 格铺开的，锚点就是 (0,0,0)，推导反而会整体偏一格。
        if "px" not in props and "py" not in props:
            continue
        model = (value or {}).get("model") if isinstance(value, dict) else None
        if not model:
            continue
        elements = block_mesh.load_model(model).get("elements") or []
        if not elements:
            continue
        extent = max(max(float(e["to"][axis]) for e in elements)
                     - min(float(e["from"][axis]) for e in elements) for axis in range(3))
        if extent <= best_extent:
            continue
        layer = props.get("layer", props.get("py", props.get("half", 0)))
        column = props.get("column", props.get("px", 0))
        row = props.get("row", 0)
        try:
            best = (int(float(layer)), int(float(column)), int(float(row)))
        except (TypeError, ValueError):
            continue
        best_extent = extent
    return best, best_extent
def anchor_triple(name: str) -> tuple[int, int, int]:
    """The cell the piece hangs from (layer, column, row); every offset is measured from it."""
    entry = shipped_shapes().get(name) or {}
    anchor = entry.get("anchor")
    if anchor:
        return tuple(int(v) for v in anchor)
    return declared_anchor(name)
def cell_offset_of(key: str, anchor: tuple[int, int, int] = (0, 0, 0)) -> list[int]:
    layer, column, row = (int(part) for part in key.split(","))
    # 游戏里格位移是"属性值减锚点"：床的锚点 column=0,row=1，用 row*16 会让每一格都朝床尾挪一格。
    return [(column - anchor[1]) * 16, (layer - anchor[0]) * 16, (row - anchor[2]) * 16]
def _cell_key(props: dict) -> str:
    """Which block position a state names: layer/column/row, or half/part for stacked pieces."""
    level = props.get("layer")
    if level is None:
        for prop, value in props.items():
            if prop in ("half", "part") and value in STACK_LEVELS:
                level = STACK_LEVELS[value]
                break
    column = props.get("column") or 0
    row = props.get("row") or 0
    try:
        return f"{int(float(level))},{int(float(column))},{int(float(row))}"
    except (TypeError, ValueError):
        return "0,0,0"
def facing_cell(props: dict) -> tuple[str, list[int]] | None:
    """A state that names its own block position through px/py: key and block-pixel offset."""
    if "px" not in props or "py" not in props:
        return None
    try:
        px = int(float(props["px"]))
        py = int(float(props["py"]))
    except (TypeError, ValueError):
        return None
    rotate = FACING_OFFSETS.get(str(props.get("facing", "north")), FACING_OFFSETS["north"])
    dx, dz = rotate(px - 1, 0)
    offset = [dx * 16, py * 16, dz * 16]
    key = f"{py},{dx},{dz}"
    return key, offset
def _variant_rotation(name: str, state) -> list | None:
    """The blockstate rotation for the state on show (x/y degrees), as FaceBakery applies it."""
    if not state or "=" not in str(state):
        return None
    data = block_mesh.blockstate(name)
    wanted = variant_props(state)
    for props, value in data.get("variants") or []:
        if all(props.get(key, "") == wanted.get(key, "") for key in wanted):
            return block_mesh.variant_matrix(float(value.get("x", 0) or 0), float(value.get("y", 0) or 0))
    # multipart 件（床）的旋转写在条件里：{"facing":"west"} -> {"model":..., "y": 270}
    for props, value in data.get("multipart") or []:
        if not all(props.get(key) == wanted.get(key) for key in props if key in wanted):
            continue
        entries = value if isinstance(value, list) else [value]
        for entry in entries:
            if isinstance(entry, dict) and ("x" in entry or "y" in entry):
                return block_mesh.variant_matrix(float(entry.get("x", 0) or 0),
                                                 float(entry.get("y", 0) or 0))
    return None
def bbox_for(name: str, state) -> list[float] | None:
    """model_bbox with the state's own variant rotation folded in."""
    rotation = _variant_rotation(name, state)
    key = tuple(tuple(row) for row in rotation) if rotation else None
    return model_bbox(name, key)
def model_bbox(name: str, rotation: tuple | None = None) -> list[float] | None:
    """The piece model's own corner box in block pixels, root transform and variant rotation included.

    The grid the cells sit on has to be the grid the model is drawn on: a turned piece is the same
    geometry turned a quarter turn, so its model box is turned too. Anchoring the cells on the
    unrotated box put every non-default facing's boxes beside the model.
    """
    models = block_mesh.state_models(name)
    if not models:
        return None
    model = block_mesh.load_model(models[0])
    elements = model.get("elements") or []
    if not elements:
        return None
    corners = []
    shift = model.get("transform") or {}
    move = shift.get("translation") or [0, 0, 0] if isinstance(shift, dict) else [0, 0, 0]
    for e in elements:
        lo = [float(e["from"][axis]) + float(move[axis]) * 16.0 for axis in range(3)]
        hi = [float(e["to"][axis]) + float(move[axis]) * 16.0 for axis in range(3)]
        for bits in range(8):
            corners.append([lo[0] if not bits & 1 else hi[0],
                            lo[1] if not bits & 2 else hi[1],
                            lo[2] if not bits & 4 else hi[2]])
    if rotation is not None:
        matrix = [list(row) for row in rotation]
        corners = [block_mesh.apply_matrix(matrix, point, block_mesh.CELL_CENTER) for point in corners]
    low = [min(point[axis] for point in corners) for axis in range(3)]
    high = [max(point[axis] for point in corners) for axis in range(3)]
    return [low[0], low[1], low[2], high[0], high[1], high[2]]
def property_ranges(name: str) -> dict[str, tuple[int, int]]:
    """Each cell property's real value range, read off the shapes the game reports."""
    entry = shipped_shapes().get(name) or {}
    ranges: dict[str, tuple[int, int]] = {}
    for key in (entry.get("variants") or {}):
        for part in key.split(","):
            prop, _, raw = part.partition("=")
            if prop not in CELL_AXIS:
                continue
            try:
                value = int(float(raw))
            except ValueError:
                continue
            low, high = ranges.get(prop, (value, value))
            ranges[prop] = (min(low, value), max(high, value))
    return ranges
def grid_offset(props: dict, ranges: dict, bbox, matrix=None,
                anchor: tuple[int, int, int] = (0, 0, 0)) -> list[int]:
    """Where a cell sits, measured from the anchor cell the way the game measures it.

    The block's own keys say which cell a state is (layer/column/row, px/py); the game turns that
    into an offset with property - anchor (DecorativeStructureBlock.rotateOffset). Guessing the
    grid from the model's corner box put a piece's boxes one row towards the foot.
    """
    offset = [0, 0, 0]
    for prop, axis in CELL_AXIS.items():
        if prop not in props or prop not in ranges:
            continue
        try:
            value = int(float(props[prop]))
        except (TypeError, ValueError):
            continue
        anchor_value = anchor[{"layer": 0, "column": 1, "row": 2}.get(prop, 0)]
        offset[axis] = (value - anchor_value) * 16
    if matrix is not None:
        # 格子之间的位移也要跟着变体转：朝西的床，行是沿 x 铺开的。
        turned = block_mesh.apply_matrix([list(row) for row in matrix], [float(v) for v in offset], [0.0, 0.0, 0.0])
        offset = [int(round(v)) for v in turned]
    return offset
def model_span(name: str) -> tuple[float, float, float] | None:
    """The piece model's own extent in block pixels: how many blocks it really covers."""
    models = block_mesh.state_models(name)
    if not models:
        return None
    model = block_mesh.load_model(models[0])
    elements = model.get("elements") or []
    if not elements:
        return None
    low = [min(float(e["from"][axis]) for e in elements) for axis in range(3)]
    high = [max(float(e["to"][axis]) for e in elements) for axis in range(3)]
    return tuple(high[axis] - low[axis] for axis in range(3))
def _cells_from_shape_table(name: str, state: str | None) -> dict[str, list] | None:
    """Multipart pieces keep their cell structure in the Java shape table, not in the blockstate.

    A multi-block piece is one model per facing with many shapes keyed column/layer/row; its blockstate has four
    entries and no cell properties at all. Reading cells off the blockstate therefore produced one
    cell and one cell lost its hitbox. The shape table is the authority here: group the variant
    keys by their cell properties and keep the ones that match the state on show.
    """
    entry = shipped_shapes().get(name) or {}
    variants = entry.get("variants") or {}
    if not variants:
        return None
    # "默认" 不是状态：variant_props 会把标签本身当成一个属性，过滤后什么都不剩。
    current = variant_props(state) if state and "=" in str(state) else {}
    cell_props = {"layer", "column", "row", "px", "py", "half", "part"}
    # 状态没写全的属性（床的 occupied）不能"全都要"——那会把坐人/空床两套形状叠起来。
    # 按形状表顺序取第一条匹配项的取值，把它钉死。
    nailing = {}
    for key in variants:
        props = variant_props(key)
        if any(props.get(p) != v for p, v in current.items() if p not in cell_props):
            continue
        for prop, value in props.items():
            if prop not in cell_props and prop not in current:
                nailing.setdefault(prop, value)
        break
    current = dict(current, **nailing)
    bbox = model_bbox(name)
    matrix = _variant_rotation(name, state)
    ranges = property_ranges(name)
    cells: dict[str, list] = {}
    for key, boxes in variants.items():
        props = variant_props(key)
        if any(props.get(p) != v for p, v in current.items() if p not in cell_props):
            continue
        if not boxes:
            continue
        keys = {prop: props[prop] for prop in CELL_AXIS if prop in props}
        if keys:
            cell = "%s,%s,%s" % (keys.get("layer", 0), keys.get("column", 0), keys.get("row", 0))
        else:
            offset = grid_offset(props, ranges, bbox, matrix, anchor_triple(name))
            cell = f"{offset[1] // 16},{offset[0] // 16},{offset[2] // 16}"
        cells[cell] = [list(box) for box in boxes]
    return cells if len(cells) > 1 else None
def _state_string(props: dict) -> str:
    return ",".join(f"{name}={props[name]}" for name in sorted(props))
