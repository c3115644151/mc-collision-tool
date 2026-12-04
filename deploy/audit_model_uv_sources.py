"""audit_model_uv_sources 的命令行入口；实现见 engine.model.uv_sources_audit。"""
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.model import uv_sources_audit  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(uv_sources_audit.main())
