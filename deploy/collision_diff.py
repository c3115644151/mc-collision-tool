#!/usr/bin/env python3
"""Every tuned cell that the game does not collide with yet, in one table.

The studio shows the same thing one block at a time (the inspector's "未同步到游戏 · N 格" chip).
This is the batch view. "Unsynced" means: a saved override, applied on top of the shape the game
really collides with, still does not match it. An artifact older than a hand-written shape is not
unsynced, and a dynamic shape with no reading at all is unknown, not different.
Read-only — it reports file:line targets, it never edits Java.

    python tools/deploy/collision_diff.py                # table on stdout
    python tools/deploy/collision_diff.py --json build/collision_diff.json
    python tools/deploy/collision_diff.py --fail         # exit 1 when anything is unsynced
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))


import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from apply_collision import diff_game, game_cells, load_overrides, state_entry  # noqa: E402
from engine.studio.index import shipped_shapes  # noqa: E402
from collision_tuner import artifact_names, java_payload, load_artifact  # noqa: E402
from engine.project import ROOT  # noqa: E402


def rows(json_out: Path | None = None) -> list[dict]:
    """One entry per block whose saved tuning differs from the shape the game collides with.

    The base is the game's own shape with the saved override on top, not the artifact: an artifact
    older than the hand-written shape is not a tuning that failed to land. No override at all means
    nothing can be unsynced.
    """
    from collision_tuner import apply_state, shipped_cells

    overrides = load_overrides()
    out = []
    for name in artifact_names():
        entry = overrides.get(name) or {}
        if not entry.get("cells") and not entry.get("variants"):
            continue
        base = shipped_cells(name) or {}
        if not base:
            continue
        lines = []
        # 覆盖按变体存时，逐状态比；默认状态那一条也一起看。
        for state in [None] + list((entry.get("variants") or {}).keys()):
            sub = state_entry(entry, state)
            if not sub.get("cells"):
                continue
            game = game_cells(name, state)
            if not game:
                continue
            cells, _applied = apply_state(name, base, state)
            lines.extend(diff_game(cells, game, state))
        if not lines:
            continue
        where = java_payload(name)
        out.append({"block": name, "cells": len(lines), "lines": lines,
                    "file": where.get("file"),
                    "targets": [{"line": row["line"], "name": row["name"]}
                                for row in where.get("lines") or []]})
    out.sort(key=lambda row: (-row["cells"], row["block"]))
    if json_out:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(json.dumps({"blocks": out}, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8", newline="\n")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", type=Path, help="write the report here")
    parser.add_argument("--fail", action="store_true", help="exit 1 when any block is unsynced")
    parser.add_argument("--only", action="append", help="restrict to these block ids")
    args = parser.parse_args()
    data = rows(args.json)
    if args.only:
        wanted = set(args.only)
        data = [row for row in data if row["block"] in wanted]
    if not data:
        print("every tuned block matches the game")
        return 0
    print(f"{len(data)} block(s) with boxes the game does not collide with:")
    for row in data:
        target = row["file"] or "(no java class found)"
        first = ", ".join(t["name"] for t in row["targets"][:3]) or "shapeFor"
        print(f"  {row['block']:26s} {row['cells']:2d} cell(s)  -> {target}  [{first}]")
    return 1 if args.fail else 0


if __name__ == "__main__":
    raise SystemExit(main())