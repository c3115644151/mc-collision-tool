"""碰撞台入口：实现见 engine.studio.tuner。"""
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.studio import tuner  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(tuner.main())