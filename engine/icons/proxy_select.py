"""item 定义里的模型 id 改写：收集、替换、拆回源模型、包一层 GUI-only select。"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from engine.icons.proxy_constants import TRANSFORM_CARRIER_MODELS


def collect_model_ids(model_node: Any) -> list[str]:
    ids = []

    def visit(node):
        if isinstance(node, dict):
            if node.get("type") == "minecraft:model" and isinstance(node.get("model"), str):
                ids.append(node["model"])
            # `model` is a resource ID only on minecraft:model nodes. On select,
            # condition and fallback nodes it is a nested model tree and must be
            # traversed; skipping it hid the actual GUI branch from both the
            # normalizer and its preview.
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    visit(model_node)
    return list(dict.fromkeys(ids))


def replace_model_ids(model_node: Any, replacements: dict[str, str]) -> Any:
    result = copy.deepcopy(model_node)

    def visit(node):
        if isinstance(node, dict):
            if node.get("type") == "minecraft:model" and node.get("model") in replacements:
                node["model"] = replacements[node["model"]]
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    visit(result)
    return result


def unwrap_generated_gui_select(model_node: Any, mod_id: str,
                                assets_root: Path | None = None) -> Any:
    """Restore only prior GUI proxy references to their source models.

    The GUI model may intentionally differ from the held/world fallback (for
    example, a framed wall painting shows a front-facing sample in inventory).
    Returning only the fallback made a second normalization silently replace
    that authored GUI choice with the world model.
    """
    if not isinstance(model_node, dict) or model_node.get("type") != "minecraft:select":
        return model_node
    if model_node.get("property") != "minecraft:display_context":
        return model_node
    cases = model_node.get("cases", [])
    gui_case = next((case for case in cases if case.get("when") in ("gui", ["gui"])), None)
    if gui_case is None or "fallback" not in model_node:
        return model_node
    gui_ids = collect_model_ids(gui_case.get("model", {}))
    if not gui_ids or not any(model_id.startswith(f"{mod_id}:item_icons/") for model_id in gui_ids):
        return model_node

    # Callers that already resolved the project pass its assets root. Falling back to cwd is
    # wrong for every runner-invoked script (mcmodel runs engine scripts from the toolkit), where
    # cwd has no src/ and the lookup used to fail silently: the GUI case was read as absent, so a
    # later normalization rebuilt the proxy from the world fallback and threw the authored GUI
    # source away. That is how the ripe basket and the lidded barrel reverted after a routine
    # regenerate.
    if assets_root is None:
        assets_root = Path.cwd() / "src/main/resources/assets" / mod_id
    replacements = {}
    for proxy_id in gui_ids:
        if not proxy_id.startswith(f"{mod_id}:item_icons/"):
            continue
        proxy_path = assets_root / "models" / f"{proxy_id.split(':', 1)[1]}.json"
        if not proxy_path.is_file():
            continue
        try:
            parent = json.loads(proxy_path.read_text(encoding="utf-8")).get("parent")
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(parent, str) and parent:
            replacements[proxy_id] = parent
    if not replacements:
        return model_node["fallback"]
    result = copy.deepcopy(model_node)
    case_index = next(index for index, case in enumerate(cases) if case is gui_case)
    result["cases"][case_index]["model"] = replace_model_ids(
        result["cases"][case_index].get("model", {}), replacements)
    if result["cases"][case_index]["model"] == result["fallback"]:
        return result["fallback"]
    return result


def wrap_gui_only(gui_model_node: Any, original_model_node: Any) -> dict[str, Any]:
    return {
        "type": "minecraft:select",
        "property": "minecraft:display_context",
        "cases": [{"when": "gui", "model": gui_model_node}],
        "fallback": copy.deepcopy(original_model_node),
    }


def replace_gui_case_model_ids(model_node: Any, replacements: dict[str, str],
                               carrier_replacement: Any | None = None) -> Any:
    """Replace only existing GUI-context model references; leave hand/world fallback intact.

    A GUI case built from a transform carrier alone has no geometry, so the item shows
    an empty slot. The generated proxy of the fallback model takes over that case;
    without one the carrier stays and the validator keeps reporting it.
    """
    result = copy.deepcopy(model_node)
    if not isinstance(result, dict) or result.get("type") != "minecraft:select" \
            or result.get("property") != "minecraft:display_context":
        return replace_model_ids(result, replacements)
    for case in result.get("cases", []):
        if case.get("when") in ("gui", ["gui"]):
            case_ids = collect_model_ids(case.get("model", {}))
            if carrier_replacement is not None and case_ids \
                    and all(model_id in TRANSFORM_CARRIER_MODELS for model_id in case_ids):
                case["model"] = copy.deepcopy(carrier_replacement)
                continue
            case["model"] = replace_model_ids(case.get("model", {}), replacements)
    return result
