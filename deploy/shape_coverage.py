"""How much of the studio's state space the game itself answered for.

Reads build/index/shapes.json (written by game-shapes from the in-game dump) and checks every state
the studio can show: a hitbox the game reported, a state the dump marked dynamic, or a hole worth
looking at. The hole list is the work list, not a pass/fail.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine import mesh as block_mesh
from engine.studio.index import shipped_shapes
from engine.studio.payload import index_blocks
from engine.studio.pieces import shipped_cells


def main() -> int:
    names = sorted(index_blocks())
    total = answered = dynamic = 0
    holes = {}
    for name in names:
        shape = shipped_shapes().get(name) or {}
        for state in block_mesh.variant_states(name):
            if "=" not in state:
                continue
            total += 1
            cells = shipped_cells(name, state)
            if cells is None:
                holes[name] = holes.get(name, 0) + 1
            else:
                answered += 1
                if shape.get("dynamic") and not (shape.get("variants") or {}):
                    dynamic += 1
    print(f"states {total} · answered {answered} · holes {total - answered}")
    for name, count in sorted(holes.items(), key=lambda kv: -kv[1])[:12]:
        print(f"  {name}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
