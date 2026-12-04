"""model_uv_audit 的命令行入口；实现见 engine.model.uv_audit。"""
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.model import uv_audit  # noqa: E402


if __name__ == "__main__":
    paths = [_Path(argument) for argument in _sys.argv[1:]]
    if not paths:
        raise SystemExit("usage: model_uv_audit.py <file.bbmodel> [...]")
    status = 0
    for candidate in paths:
        status |= uv_audit.audit(candidate)
    raise SystemExit(status)
