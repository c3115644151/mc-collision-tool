"""build_game_icon_sheet 的命令行入口；实现见 engine.icons.sheet。"""
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.icons import sheet  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(sheet.main())
