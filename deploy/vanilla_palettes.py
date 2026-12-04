"""vanilla_palettes 的命令行入口；实现见 engine.model.vanilla_palettes。"""
import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))

from engine.model import vanilla_palettes  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(vanilla_palettes.main())
