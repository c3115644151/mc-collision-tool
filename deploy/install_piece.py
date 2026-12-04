#!/usr/bin/env python3
"""One entry point for the engine half of installing a model.

The toolkit already had every step, but each one expected a different set of arguments and a
person had to remember the order (and that the normalisers must run after the importer). This
command reads one small spec and runs those steps in that order.

The plan itself lives in engine/model/install.py; this is the part that runs it.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path

from mcmodel.registry import BY_NAME
from engine.model.install import SpecError, load_spec, plan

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

    steps = plan(spec, args.root, {name: list(command.default_args) for name, command in BY_NAME.items()})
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
