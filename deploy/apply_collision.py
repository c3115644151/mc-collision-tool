"""apply_collision 的命令行入口；实现见 engine.collision.write_boxes。"""
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.collision import write_boxes  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(write_boxes.main())
