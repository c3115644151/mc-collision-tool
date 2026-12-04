"""Where the studio reads and writes: collision artifacts, overrides and model sources."""
from __future__ import annotations

from engine import project as project_paths

from engine.project import collision_overrides, model_sources

ARTIFACTS = project_paths.ROOT / "build" / "collision"
SOURCES = model_sources()
OVERRIDES = collision_overrides()
