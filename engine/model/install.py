"""What a piece spec must say, and the steps that install it (pure: no execution)."""
from __future__ import annotations

import json
from pathlib import Path

from engine.project import mod_id


REQUIRED = ("source", "block_id")
OPTIONAL = ("model_out", "texture_out", "icon", "mod_id", "notes")


class SpecError(ValueError):
    pass

def load_spec(path: Path) -> dict:
    try:
        spec = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SpecError(f"{path}: spec file does not exist")
    except json.JSONDecodeError as error:
        raise SpecError(f"{path}: not valid JSON ({error.msg} at line {error.lineno})")
    if not isinstance(spec, dict):
        raise SpecError(f"{path}: a spec is a JSON object")

    missing = [key for key in REQUIRED if not spec.get(key)]
    if missing:
        raise SpecError(f"{path}: missing required key(s): {', '.join(missing)}")
    unknown = sorted(set(spec) - set(REQUIRED) - set(OPTIONAL))
    if unknown:
        # An ignored key is a spec the author believes in and the tool does not read.
        raise SpecError(f"{path}: unknown key(s): {', '.join(unknown)}; "
                        f"known keys are {', '.join(REQUIRED + OPTIONAL)}")
    return spec


def plan(spec: dict, root: Path, defaults: dict[str, list[str]]) -> list[tuple[str, list[str]]]:
    """The steps, in order, as (command name, arguments) pairs."""
    namespace = spec.get("mod_id") or mod_id()
    assets = root / "src/main/resources/assets" / namespace
    model_out = Path(spec.get("model_out") or assets / "models/block" / f"{spec['block_id']}.json")
    texture_out = Path(spec.get("texture_out") or assets / "textures/block" / f"{spec['block_id']}.png")

    steps: list[tuple[str, list[str]]] = [("uv-audit", [])]
    importer = [spec["source"], "--model-out", str(model_out), "--texture-out", str(texture_out)]
    if spec.get("mod_id"):
        importer += ["--mod-id", spec["mod_id"]]
    steps.append(("import-bbmodel", importer))
    # After the importer, never before: the normalisers only clean what already exists.
    steps += [("norm-light", []), ("norm-particles", [])]
    if spec.get("icon"):
        steps.append(("norm-icons", list(defaults["norm-icons"])))
        steps.append(("gate-icon-proxies", []))
    steps += [("gate-light", []), ("gate-portable", [])]
    return steps
