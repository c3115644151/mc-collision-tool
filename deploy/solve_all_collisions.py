"""solve_all_collisions 的命令行入口；实现见 engine.collision.solve。"""
import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))

from engine.collision import solve  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(solve.main())
