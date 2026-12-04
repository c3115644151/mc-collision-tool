"""normalize_block_model_lighting 的命令行入口；实现见 engine.model.lighting。"""
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.model import lighting  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(lighting.main())
