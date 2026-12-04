"""Check the toolkit structure against tools/ARCHITECTURE.md.

Each row the contract names has a budget. --fail (the gate form) fails when a row exceeds its
budget, so the debts that were converged cannot creep back: a new sys.path insert, a new 400-line
file, a new cycle. The three remaining bootstraps are named in ARCHITECTURE.md: deploy/_entry.py is
the by-path entry bootstrap, and the two plug-in loaders run inside a project process where the
toolkit root is not on sys.path yet.
"""
from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2]
SKIP = {".git", "node_modules", "build", "__pycache__", ".venv"}

#: Row -> the most the contract still allows. Raising a number here is the deliberate act; a change
#: that exceeds one fails the gate instead of quietly adding a line to a report nobody reads.
BUDGET = {
    "bootstrap": 3,      # deploy/_entry.py + geometry_plugin.py + icons/icon_layers.py
    "oversized": 0,      # no file over 400 lines
    "mutable-state": 3,  # three test fixtures; no production module may cache at module level
    "cross-layer": 0,
    "cycles": 0,
}


def py_files() -> list[Path]:
    out = []
    for path in TOOLS.rglob("*.py"):
        if any(part in SKIP for part in path.parts):
            continue
        out.append(path)
    return sorted(out)


def layer_of(path: Path) -> str:
    rel = path.relative_to(TOOLS)
    top = rel.parts[0]
    if top in ("mcmodel", "engine", "deploy", "collision", "common"):
        return top
    return "other"


def module_name(path: Path) -> str:
    return path.stem


def local_imports(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def is_sys_path_insert(node: ast.AST) -> bool:
    """True only for `sys.path.insert/append(...)`.

    A plain `entries.insert(0, x)` is a list operation, not a bootstrap: matching any call named
    `insert` counted one of those as a sys.path row.
    """
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
        return False
    if node.func.attr not in ("insert", "append"):
        return False
    owner = node.func.value
    return isinstance(owner, ast.Attribute) and owner.attr == "path"


def module_state(tree: ast.Module) -> list[str]:
    """Module-level assignments that build a container: the caches the contract forbids."""
    found = []
    for node in tree.body:
        targets: list[ast.expr] = []
        value = None
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.value
        if value is None or not targets:
            continue
        name = getattr(targets[0], "id", None)
        if not name or name.isupper():
            continue
        if isinstance(value, (ast.Dict, ast.List, ast.Set, ast.DictComp, ast.ListComp, ast.SetComp)):
            found.append(name)
        elif isinstance(value, ast.Call):
            callee = getattr(value.func, "id", "") or getattr(value.func, "attr", "")
            if callee in ("dict", "list", "set", "defaultdict", "OrderedDict", "Counter"):
                found.append(name)
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fail", action="store_true", help="exit 1 when any rule row is non-empty")
    args = parser.parse_args(argv)

    trees = {}
    lines = {}
    for path in py_files():
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
            trees[path] = ast.parse(text)
            lines[path] = len(text.splitlines())
        except SyntaxError:
            continue
    names = {module_name(p): p for p in trees}
    imports = {p: local_imports(t) for p, t in trees.items()}

    sys.path_rows = [p for p, t in trees.items()
                     if "sys" in imports[p] and any(is_sys_path_insert(n) for n in ast.walk(t))]
    big = sorted(((lines[p], p) for p in trees if lines[p] > 400 and p.suffix == ".py"), reverse=True)
    state = [(p, module_state(trees[p])) for p in trees if module_state(trees[p])]
    cross = []
    for p, imps in imports.items():
        here = layer_of(p)
        for name in imps:
            other = names.get(name)
            if other is None:
                continue
            there = layer_of(other)
            if here == "deploy" and there in ("collision", "mcmodel"):
                cross.append((p, name, there))
            if here == "engine" and there in ("deploy", "collision", "mcmodel"):
                cross.append((p, name, there))

    graph = {p: {names[n] for n in imports[p] if n in names and names[n] != p} for p in trees}
    cycles = []
    for start in graph:
        stack = [(start, [start])]
        seen = set()
        while stack:
            node, path = stack.pop()
            for nxt in graph.get(node, ()):
                if nxt == start:
                    cycles.append(path + [start])
                elif nxt not in path and nxt not in seen:
                    seen.add(nxt)
                    stack.append((nxt, path + [nxt]))
        if len(cycles) > 40:
            break

    def rel(p: Path) -> str:
        return str(p.relative_to(TOOLS)).replace(chr(92), "/")

    print(f"modules: {len(trees)} .py · bootstrap sys.path: {len(sys.path_rows)}")
    print(f"oversized (>400 lines): {len(big)}")
    for size, p in big[:12]:
        print(f"  {size:5d}  {rel(p)}")
    print(f"module-level mutable state: {len(state)}")
    for p, found in state[:12]:
        print(f"  {rel(p)}: {", ".join(found)}")
    print(f"cross-layer imports (deploy→collision/mcmodel, engine→others): {len(cross)}")
    for p, name, there in cross[:12]:
        print(f"  {rel(p)} → {name} ({there})")
    print(f"import cycles: {len(cycles)}")
    for path in cycles[:5]:
        print("  " + " → ".join(rel(p) for p in path))

    counts = {"bootstrap": len(sys.path_rows), "oversized": len(big), "mutable-state": len(state),
              "cross-layer": len(cross), "cycles": len(cycles)}
    if args.fail:
        over = [(row, count, BUDGET[row]) for row, count in counts.items() if count > BUDGET[row]]
        for row, count, budget in over:
            print(f"over budget: {row} {count} > {budget}")
        return 1 if over else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())