#!/usr/bin/env python3
"""One entry point for the engine half of installing a model.

The toolkit already had every step, but each one expected a different set of arguments and a
person had to remember the order (and that the normalisers must run after the importer). This
command reads one small spec and runs those steps in that order.

What it deliberately does not do:
  * it writes no content of its own -- every step is a registry command, so `mcmodel run <name>`
    stays the way to rerun or debug one of them;
  * collision shapes and the GUI icon are opt-in keys: their defaults differ per piece, and a
    silent guess is worse than a missing file the gate can point at;
  * `--dry-run` prints the plan. Use it first: the plan is the documentation of what "install"
    means for this piece, and it is the thing to review before a run touches src/.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from mcmodel.registry import BY_NAME  # noqa: E402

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


def plan(spec: dict, root: Path) -> list[tuple[str, list[str]]]:
    """The steps, in order, as (command name, arguments) pairs."""
    from engine.project import mod_id as project_mod_id

    namespace = spec.get("mod_id") or project_mod_id()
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
        steps.append(("norm-icons", list(BY_NAME["norm-icons"].default_args)))
        steps.append(("gate-icon-proxies", []))
    steps += [("gate-light", []), ("gate-portable", [])]
    return steps


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="print the plan and stop")
    parser.add_argument("--root", type=Path, default=TOOLS.parent)
    args = parser.parse_args()

    try:
        spec = load_spec(args.spec)
    except SpecError as error:
        print(error, file=sys.stderr)
        return 2

    steps = plan(spec, args.root)
    unknown = [name for name, _ in steps if name not in BY_NAME]
    if unknown:
        print(f"install plan names commands the table does not have: {unknown}", file=sys.stderr)
        return 2

    for index, (name, extra) in enumerate(steps, start=1):
        print(f"{index:2d}. {name}" + (f"  {' '.join(extra)}" if extra else ""))
    if args.dry_run:
        print("\ndry run: nothing was executed")
        return 0

    from mcmodel.cli import run_script

    for index, (name, extra) in enumerate(steps, start=1):
        command = BY_NAME[name]
        print(f"\n=== {index}/{len(steps)} {name} ===")
        if run_script(command.script, extra, command.verb) != 0:
            print(f"install stopped at step {index} ({name}); rerun it with: "
                  f"python -m mcmodel run {name} {' '.join(extra)}", file=sys.stderr)
            return 1
    print(f"\ninstalled {spec['block_id']} in {len(steps)} steps")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())