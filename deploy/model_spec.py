#!/usr/bin/env python3
"""What a model set must satisfy, and whose problem every deviation is.

The tool cannot be everything to every project: a blockstate may be malformed, a model may point at
a file nobody shipped, a multi-cell piece may have no cell names, an artefact may carry a box outside
the block, or a look may be a loader this tool cannot draw. Each of those is somebody else's problem
in a different way, so every finding carries a class:

    data-defect   the assets contradict themselves or the format; the project decides, the tool reports
    undeclared    nothing in the project's data says what this means (naming, placement, icon route)
    unsupported   the tool cannot represent it; it must say so and fall back to the game's own truth
    tool-bug      the tool's own output breaks a rule the format guarantees (never a project's fault)

The gate fails on data-defect and tool-bug. undeclared and unsupported are reported, not judged:
a tool that "fixes" them by guessing would hide the project's problem and bind itself to one mod.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

CLASSES = ("data-defect", "undeclared", "unsupported", "tool-bug")
FAILING = frozenset({"data-defect", "tool-bug"})
CELL_NAME = re.compile(r"_(l|c|r)\d+$")
CELL_PROPS = ("layer", "column", "row")


def _namespace(model_id: str) -> str:
    return model_id.partition(":")[0] if ":" in model_id else ""


def _model_path(assets: Path, model_id: str, mod: str) -> Path:
    """assets is one namespace root already; a model of ours lives under models/<relative>.json."""
    namespace, _, relative = model_id.partition(":")
    if not _:
        namespace, relative = mod, model_id
    return assets / "models" / f"{relative}.json" if namespace == mod else Path()


def _refs(blockstate: dict) -> list[str]:
    refs = []
    for body in (blockstate.get("variants") or {}).values():
        if isinstance(body, dict) and body.get("model"):
            refs.append(body["model"])
        elif isinstance(body, str):
            refs.append(body)
    for part in blockstate.get("multipart") or []:
        if isinstance(part, dict) and part.get("apply", {}).get("model"):
            refs.append(part["apply"]["model"])
    return refs


def _bbox(path: Path) -> list[float] | None:
    """Union of the model's own element corners, or None when the geometry lives in a parent."""
    try:
        model = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    elements = model.get("elements") or []
    if not elements:
        return None
    low = [min(float(e["from"][axis]) for e in elements) for axis in range(3)]
    high = [max(float(e["to"][axis]) for e in elements) for axis in range(3)]
    return low + high


def _whole_piece(box: list[float] | None) -> bool:
    """A model that reaches past its own cell is one piece drawn whole, not a cell slice."""
    if not box:
        return True          # 几何在父模型里：工具无从判断，按整件处理
    return any(value < -1e-6 for value in box[:3]) or any(value > 16 + 1e-6 for value in box[3:])


def _props(blockstate: dict) -> set[str]:
    names: set[str] = set()
    for key in (blockstate.get("variants") or {}):
        for chunk in str(key).split(","):
            name, _, _value = chunk.partition("=")
            if name:
                names.add(name.strip())
    return names


def findings(assets: Path, artifacts: Path | None = None, mod: str | None = None) -> list[dict]:
    """Every deviation found in one assets tree, each with the class that owns it."""
    mod = mod or assets.name
    out: list[dict] = []
    for state_path in sorted((assets / "blockstates").glob("*.json")):
        block = state_path.stem
        try:
            blockstate = json.loads(state_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            out.append({"class": "data-defect", "block": block, "path": str(state_path),
                        "detail": f"blockstate 不是合法 JSON：{error}"})
            continue
        refs = _refs(blockstate)
        if not refs:
            out.append({"class": "data-defect", "block": block, "path": str(state_path),
                        "detail": "blockstate 里没有任何模型引用"})
            continue
        missing = sorted({ref for ref in refs
                          if _namespace(ref) in (mod, "") and not _model_path(assets, ref, mod).is_file()})
        for ref in missing:
            out.append({"class": "data-defect", "block": block, "path": str(state_path),
                        "detail": f"引用的模型不在磁盘上：{ref}"})
        # 加载器可能写在 blockstate 里，也可能写在模型文件里；两边都看，否则"画得出但图标管线不处理"
        # 的方块会被漏掉。
        loaders = [body.get("loader") or (body.get("apply") or {}).get("loader")
                   for body in (blockstate.get("variants") or {}).values() if isinstance(body, dict)]
        for ref in refs:
            path = _model_path(assets, ref, mod)
            if path and path.is_file():
                try:
                    loaders.append(json.loads(path.read_text(encoding="utf-8")).get("loader"))
                except json.JSONDecodeError:
                    pass
        if any(loader and loader != "minecraft:normal" for loader in loaders):
            out.append({"class": "unsupported", "block": block, "path": str(state_path),
                        "detail": "非 JSON 模型加载器：网格能画，图标管线不处理"})
        cell_models = [ref for ref in sorted(set(refs)) if _namespace(ref) in (mod, "")]
        boxes = {ref: _bbox(_model_path(assets, ref, mod)) for ref in cell_models
                 if _model_path(assets, ref, mod).is_file()}
        # 整件模型（有轴伸出这一格）按绝对坐标画就是对的；只有"每格一个模型、每个都装得进一格"
        # 才真的需要命名或 cell map —— 否则工具不知道该把它放到哪一格。
        ambiguous = (any(name in CELL_PROPS for name in _props(blockstate))
                     and not any(CELL_NAME.search(ref) for ref in refs)
                     and len(cell_models) > 1
                     and not any(_whole_piece(box) for box in boxes.values()))
        if ambiguous:
            # 没有按格命名不等于错：模型可能本来就是整件绝对坐标。只是工具无从知道该不该偏移，
            # 需要工程声明（显式 cell map 或命名后缀），所以这是"缺声明"，不是"数据有错"。
            out.append({"class": "undeclared", "block": block, "path": str(state_path),
                        "detail": "有格子属性，但模型既没有 _l/_c/_r 命名也没有显式 cell map：偏移只能靠猜"})

    if artifacts and artifacts.is_dir():
        for path in sorted(artifacts.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as error:
                out.append({"class": "tool-bug", "block": path.stem, "path": str(path),
                            "detail": f"工件不是合法 JSON：{error}"})
                continue
            if not any((data.get("cells") or {}).values()):
                # 求解结果为空不等于方块没有碰撞：斜体/贴片会被求解器跳过。工具说清"没解出来"，
                # 由人判断是模型形态问题还是工具能力问题，而不是让空工件冒充"不需要碰撞"。
                out.append({"class": "unsupported", "block": path.stem, "path": str(path),
                            "detail": "工件里没有任何盒子：求解输入没有可用的轴对齐立方体"
                                      "（模型没有 elements，或全是斜体被跳过）"})
                continue
            for cell, boxes in (data.get("cells") or {}).items():
                bad = [box for box in boxes
                       if len(box) != 6 or not all(0 <= value <= 16 for value in box)
                       or any(box[i] >= box[i + 3] for i in (0, 1, 2))]
                if bad:
                    # 求解器会产出零厚度的盒子（贴片模型），而 apply_collision 拒收它们：
                    # 工件与落地脚本自相矛盾，这是工具自己的问题，重跑一次求解就能看出来。
                    out.append({"class": "tool-bug", "block": path.stem, "path": str(path),
                                "detail": f"格子 {cell} 有 {len(bad)} 个零厚/越界盒子，"
                                          f"apply_collision 会拒收：例 {bad[0]}"})
    return out


def report(findings_: list[dict]) -> dict:
    counts = {name: sum(1 for item in findings_ if item["class"] == name) for name in CLASSES}
    return {"counts": counts, "findings": findings_}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, default=None)
    parser.add_argument("--artifacts", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from engine import project as project_paths  # noqa: E402  (the only place that knows where the project lives)

    assets = args.assets or project_paths.assets_root()
    artifacts = args.artifacts or project_paths.ROOT / "build" / "collision"
    out = args.out or project_paths.ROOT / "build" / "spec_report.json"
    data = report(findings(assets, artifacts))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("spec report: " + str(out))
    print("  " + ", ".join(f"{name}={count}" for name, count in data["counts"].items()))
    for item in data["findings"]:
        print(f"  [{item['class']}] {item['block']}: {item['detail']}")
    return 1 if any(item["class"] in FAILING for item in data["findings"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
