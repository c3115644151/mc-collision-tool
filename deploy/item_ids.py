#!/usr/bin/env python3
"""Which registered items are real inventory items, and which are internal parts.

ModItems.java registers both player-facing items and internal render parts
(globe_sphere_render, wheelbarrow_wheel, weather_vane_base, ...). A registered id is
not proof that the item belongs in a GUI icon sheet, so the creative tab list is the
source of truth for "official": ModCreativeTabs.java is what the player can actually
pick, and anything registered but absent there is a component.

Usage: python tools/deploy/item_ids.py [--root DIR] [--all]
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REGISTRATION = re.compile(
    r"DeferredItem<\w+>\s+(\w+)\s*=\s*ITEMS\.register\w*\(\s*\"([a-z0-9_]+)\"")
TAB_ENTRY = re.compile(r"ModItems\.(\w+)")
SECTION = re.compile(r"//\s*==\s*(\d{2})\s+(.+?)\s*$", re.M)


def _java_source(root: Path, filename: str) -> Path:
    """Find one registration file without assuming the project's package name.

    The path used to be hardcoded to this project's package. Any mod that keeps the conventional
    file name under src/main/java works instead, and an ambiguous or missing file fails with the
    file name in the message rather than a bare FileNotFoundError.
    """
    matches = sorted((root / "src" / "main" / "java").rglob(filename))
    if not matches:
        raise SystemExit(f"{filename} not found under src/main/java: the item order has no source")
    if len(matches) > 1:
        raise SystemExit(f"{filename} found {len(matches)} times under src/main/java; keep one")
    return matches[0]


def registered_items(root: Path) -> dict[str, str]:
    """constant name -> item id, for every ITEMS.register* call in ModItems.java."""
    source = _java_source(root, "ModItems.java").read_text(encoding="utf-8")
    return {name: item_id for name, item_id in REGISTRATION.findall(source)}


def _tab_source(root: Path) -> str:
    return _java_source(root, "ModCreativeTabs.java").read_text(encoding="utf-8")


def tab_items(root: Path) -> set[str]:
    """Item ids the creative tab offers; variants of one item collapse to that id."""
    by_name = registered_items(root)
    return {by_name[name] for name in TAB_ENTRY.findall(_tab_source(root)) if name in by_name}


def tab_sections(root: Path) -> list[tuple[str, list[str]]]:
    """The creative tab in file order, cut at the "// == NN 标题" banners.

    The Java file is the only truth for the order the player sees; the tuner reads the
    same banners, so a section moved in Java moves in the icon grid too (a test asserts
    both sides agree, and that every tab id appears exactly once).
    """
    by_name = registered_items(root)
    sections: list[tuple[str, list[str]]] = []
    current: list[str] | None = None
    for line in _tab_source(root).splitlines():
        banner = SECTION.search(line)
        if banner:
            current = []
            sections.append((f"{banner.group(1)} {banner.group(2)}", current))
            continue
        if current is None:
            continue
        for name in TAB_ENTRY.findall(line):
            item_id = by_name.get(name)
            if item_id is not None and item_id not in current:
                current.append(item_id)
    if not sections:
        # 还没有分节标记时退化成"文件里的出现顺序"，不让调用方拿到空列表。
        order: list[str] = []
        for name in TAB_ENTRY.findall(_tab_source(root)):
            item_id = by_name.get(name)
            if item_id is not None and item_id not in order:
                order.append(item_id)
        return [("", order)] if order else []
    return [(title, ids) for title, ids in sections if ids]


def official_items(root: Path) -> list[str]:
    """Player-facing ids in creative-tab order (sections flattened, duplicates collapsed)."""
    return [item_id for _title, ids in tab_sections(root) for item_id in ids]


def component_items(root: Path) -> list[str]:
    return sorted(set(registered_items(root).values()) - tab_items(root))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--all", action="store_true", help="list registered ids instead of official ones")
    parser.add_argument("--components", action="store_true", help="list registered ids the creative tab hides")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.components:
        ids = component_items(root)
    elif args.all:
        ids = sorted(registered_items(root).values())
    else:
        ids = official_items(root)
    print(" ".join(ids))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())