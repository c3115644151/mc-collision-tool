"""Where each face samples the texture, as numbers.

The reader lives in engine/studio/uv_probe.py; this is the command line.
"""
from __future__ import annotations
import _entry  # noqa: F401  按路径运行时把工具仓根放进 sys.path


from engine.studio.uv_probe import main


if __name__ == "__main__":
    raise SystemExit(main())
