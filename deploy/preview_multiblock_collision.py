"""preview_multiblock_collision 的命令行入口；实现见 engine.collision.preview_multiblock。"""
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.collision import preview_multiblock  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(preview_multiblock.main())
