#!/usr/bin/env python3
"""Print the implementation contract: the checklist a model is judged against before it ships.

The document is the artefact (`IMPLEMENTATION_CONTRACT.md` next to this script); this only puts it one
command away, so "what counts as done" is answerable without opening the repository.
"""
from __future__ import annotations

import argparse
from pathlib import Path

CONTRACT = Path(__file__).resolve().parent / "IMPLEMENTATION_CONTRACT.md"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--section", default="", help="only print headings containing this text")
    args = parser.parse_args()
    if not CONTRACT.is_file():
        print(f"missing contract: {CONTRACT}")
        return 1
    text = CONTRACT.read_text(encoding="utf-8")
    if not args.section:
        print(text)
        return 0
    wanted = args.section.lower()
    block: list[str] = []
    keep = False
    for line in text.splitlines():
        if line.startswith("#"):
            keep = wanted in line.lower()
        if keep:
            block.append(line)
    if not block:
        # 词只出现在正文里（如 "GameTest" 是一条 bullet）时，退化成按行筛，别让 --section 只能查标题。
        block = [line for line in text.splitlines() if wanted in line.lower()]
    print("\n".join(block) if block else f"nothing mentions {args.section!r}")
    return 0 if block else 1


if __name__ == "__main__":
    raise SystemExit(main())
