#!/usr/bin/env python3
"""Fail if the toolkit source names one project’s content.  [engine purity]

A toolkit command may take a path, a model set or an id from its caller. What it may not do is
ship that content in its own source: not the mod id, not this project’s block and item ids, not
the names of the art it happens to be used on. Those live in the project, in
`artwork/index/engine_purity_terms.json`, which this gate reads when a project checkout is present.

Without a project the gate still runs: it has nothing to match against, so it checks the structural
part only (a toolkit root holds toolkit files, no stray build or scratch directories).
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
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine.project import ROOT, artwork_root  # noqa: E402

TOOLKIT = Path(__file__).resolve().parents[1]
TEXT = {".py", ".md", ".mjs", ".html", ".json", ".ps1", ".yml", ".yaml", ".toml", ".txt", ".css"}
SKIP_DIRS = {".git", "node_modules", "build", "__pycache__", ".venv"}
ROOT_ALLOW = {"deploy", "engine", "collision", "common", "mcmodel", "mcpfabric", "mcpmod", "tools",
              "package.json", "package-lock.json", "README.md", "CHANGELOG.md", "LICENSE",
              ".gitignore", ".gitattributes", ".git", ".github", "build", "ARCHITECTURE.md"}


def terms_file() -> Path:
    return artwork_root() / "index" / "engine_purity_terms.json"


def load_terms() -> tuple[str, list[str]]:
    path = terms_file()
    if not path.is_file():
        return "", []
    data = json.loads(path.read_text(encoding="utf-8"))
    return str(data.get("mod_id") or ""), [str(t) for t in data.get("terms") or []]


def scan(words: list[str]) -> list[str]:
    if not words:
        return []
    pattern = re.compile(r"(?<![\w])(" + "|".join(map(re.escape, sorted(words, key=len, reverse=True))) + r")(?![\w])", re.I)
    hits: list[str] = []
    for path in TOOLKIT.rglob("*"):
        if not path.is_file() or path.suffix not in TEXT:
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for number, line in enumerate(text.splitlines(), 1):
            match = pattern.search(line)
            if match:
                hits.append(f"{path.relative_to(TOOLKIT)}:{number}: {match.group(0)} — {line.strip()[:110]}")
    return hits


class EnginePurityTest(unittest.TestCase):
    def test_no_project_content_in_the_toolkit(self) -> None:
        mod_id, terms = load_terms()
        if not mod_id and not terms:
            self.skipTest("no project terms file (artwork/index/engine_purity_terms.json) in this checkout")
        hits = scan(([mod_id] if mod_id else []) + terms)
        self.assertEqual([], hits, "toolkit source names project content:\n" + "\n".join(hits[:40]))

    def test_toolkit_root_holds_only_toolkit_files(self) -> None:
        extra = sorted(p.name for p in TOOLKIT.iterdir() if p.name not in ROOT_ALLOW)
        self.assertEqual([], extra, f"stray entries in the toolkit root: {extra}")


if __name__ == "__main__":
    unittest.main(verbosity=2)