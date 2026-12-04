"""import_simple_cube_block 的命令行入口；实现见 engine.model.simple_cube。"""
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.model import simple_cube  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(simple_cube.main())
