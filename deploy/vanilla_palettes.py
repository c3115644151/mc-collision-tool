"""vanilla_palettes 的命令行入口；实现见 engine.model.vanilla_palettes。"""
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.model import vanilla_palettes  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(vanilla_palettes.main())
