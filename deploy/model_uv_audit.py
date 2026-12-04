"""model_uv_audit 的命令行入口；实现见 engine.model.uv_audit。"""
import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))

from engine.model import uv_audit  # noqa: E402


if __name__ == "__main__":
    paths = [_Path(argument) for argument in _sys.argv[1:]]
    if not paths:
        raise SystemExit("usage: model_uv_audit.py <file.bbmodel> [...]")
    status = 0
    for candidate in paths:
        status |= uv_audit.audit(candidate)
    raise SystemExit(status)
