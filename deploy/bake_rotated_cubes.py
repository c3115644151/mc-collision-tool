"""bake_rotated_cubes 的命令行入口；实现见 engine.model.rotated_cubes。"""
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.model import rotated_cubes  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(rotated_cubes.main())
