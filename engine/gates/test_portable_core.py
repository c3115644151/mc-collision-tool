#!/usr/bin/env python3
"""Gate: the engine closure does not know this project's name or its content.

A command marked `engine` in the registry is the part of the toolkit another mod could take.
That promise dies quietly: someone adds `assets/<mod_id>` to a shared helper, the helper is
imported by an engine command, and the toolkit is project-bound again with no diff that says so.

This gate walks the import graph from every engine command and fails if any shipped file in that
closure mentions the project's id or one of its content words (a variant family, a currency, a model
id). Files reachable only from `project` commands are out of scope, and so are the test files in
the closure: a test is allowed to hold one of our blocks up as a fixture, a tool another mod runs is
not. Wording that belongs to the content lives in artwork/index/*.json.
"""
from __future__ import annotations



import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2]
GATES = TOOLS / "engine" / "gates"
DEPLOY = TOOLS / "deploy"


def module_path(name: str) -> Path | None:
    """Where a script named in the command table actually lives: gates first, then entries."""
    for base in (GATES, DEPLOY):
        candidate = base / f"{name}.py"
        if candidate.is_file():
            return candidate
    return None

from mcmodel.registry import engine_commands  # noqa: E402

# The names that make a file project-bound come from the project, not from this file: the
# same list the purity gate uses (artwork/index/engine_purity_terms.json). A toolkit with no
# project has nothing to match against and skips.
import json  # noqa: E402
from engine.project import artwork_root  # noqa: E402

_terms_path = artwork_root() / "index" / "engine_purity_terms.json"
if not _terms_path.is_file():
    print("no project terms file in this checkout: the engine closure has nothing to match")
    raise SystemExit(0)
_data = json.loads(_terms_path.read_text(encoding="utf-8"))
PROJECT_LITERALS = tuple([str(_data.get("mod_id") or "")] + [str(t) for t in _data.get("terms") or []] if _data.get("mod_id") else [str(t) for t in _data.get("terms") or []])


IMPORT = re.compile(r"^\s*(?:from\s+([A-Za-z0-9_]+)\s+import|import\s+([A-Za-z0-9_]+))", re.M)


def local_imports(path: Path) -> set[str]:
    names = set()
    for match in IMPORT.finditer(path.read_text(encoding="utf-8", errors="replace")):
        name = match.group(1) or match.group(2)
        if module_path(name) and name != path.stem:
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
        path = module_path(name)
        if path:
            stack.extend(local_imports(path) - seen)
    return seen


roots = {command.script[:-3] for command in engine_commands() if command.script.endswith(".py")}
graph = sorted(closure(roots))

problems: list[str] = []
for name in graph:
    if name.startswith("test_"):
        continue      # 测试拿我们的方块当夹具是允许的；被分发的工具里不许出现
    path = module_path(name)
    text = path.read_text(encoding="utf-8", errors="replace")
    for number, line in enumerate(text.splitlines(), start=1):
        lowered = line.lower()
        if any(literal and literal.lower() in lowered for literal in PROJECT_LITERALS):
            relative = path.relative_to(TOOLS).as_posix()
            problems.append(f"{relative}:{number}: {line.strip()[:100]}")

print(f"engine closure: {len(graph)} files from {len(roots)} engine commands")
if problems:
    print(f"{len(problems)} project reference(s) inside the engine closure:", file=sys.stderr)
    for problem in problems:
        print(f"  {problem}", file=sys.stderr)
    print("  resolve with deploy/project_paths.py (mod_id / assets_root / block_models) "
          "or take the project name out of the default argument", file=sys.stderr)
    raise SystemExit(1)
print("no project literal in the engine closure")
