"""shot_audit 的命令行入口；实现见 engine.studio.shot_audit。"""
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.studio import shot_audit  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(shot_audit.main())
