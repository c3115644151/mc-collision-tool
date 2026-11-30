#!/usr/bin/env python3
"""Gate: the engine closure does not know this project's name.

A command marked `engine` in the registry is the part of the toolkit another mod could take.
That promise dies quietly: someone adds `assets/<mod_id>` to a shared helper, the helper is
imported by an engine command, and the toolkit is project-bound again with no diff that says so.

This gate walks the import graph from every engine command and fails if any file in that closure
mentions the project's id. Files reachable only from `project` commands are out of scope: a
generator for one of our pieces is allowed to know the piece exists.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
DEPLOY = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

from mcmodel.registry import engine_commands  # noqa: E402

# The names that make a file project-bound. Assembled so this gate does not match itself.
PROJECT_LITERALS = ("pastoral" + "_home", "pastoral" + "home", "pastoral" + "-home")

IMPORT = re.compile(r"^\s*(?:from\s+([A-Za-z0-9_]+)\s+import|import\s+([A-Za-z0-9_]+))", re.M)


def local_imports(path: Path) -> set[str]:
    names = set()
    for match in IMPORT.finditer(path.read_text(encoding="utf-8", errors="replace")):
        name = match.group(1) or match.group(2)
        if (DEPLOY / f"{name}.py").is_file() and name != path.stem:
            names.add(name)
    return names


def closure(roots: set[str]) -> set[str]:
    seen: set[str] = set()
    stack = list(roots)
    while stack:
        name = stack.pop()
        if name in seen:
            continue
        seen.add(name)
        path = DEPLOY / f"{name}.py"
        if path.is_file():
            stack.extend(local_imports(path) - seen)
    return seen


roots = {command.script[:-3] for command in engine_commands() if command.script.endswith(".py")}
graph = sorted(closure(roots))

problems: list[str] = []
for name in graph:
    path = DEPLOY / f"{name}.py"
    text = path.read_text(encoding="utf-8", errors="replace")
    for number, line in enumerate(text.splitlines(), start=1):
        lowered = line.lower()
        if any(literal in lowered for literal in PROJECT_LITERALS):
            problems.append(f"deploy/{name}.py:{number}: {line.strip()[:100]}")

print(f"engine closure: {len(graph)} files from {len(roots)} engine commands")
if problems:
    print(f"{len(problems)} project reference(s) inside the engine closure:", file=sys.stderr)
    for problem in problems:
        print(f"  {problem}", file=sys.stderr)
    print("  resolve with deploy/project_paths.py (mod_id / assets_root / block_models) "
          "or take the project name out of the default argument", file=sys.stderr)
    raise SystemExit(1)
print("no project literal in the engine closure")
