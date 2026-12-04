"""split_model_parts 的命令行入口；实现见 engine.model.split_parts。"""
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.model import split_parts  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(split_parts.main())
