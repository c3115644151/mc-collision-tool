"""label_coverage 的命令行入口；实现见 engine.studio.label_coverage。"""
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.studio import label_coverage  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(label_coverage.main())
