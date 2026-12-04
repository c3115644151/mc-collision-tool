"""Collision artifacts on disk: the solved boxes the studio reads and writes."""
from __future__ import annotations

import json
from pathlib import Path

from engine import project as project_paths

ARTIFACTS = project_paths.ROOT / "build" / "collision"

def artifact_path(name: str) -> Path:
    return ARTIFACTS / f"{name}.json"
def artifact_names() -> list[str]:
    if not ARTIFACTS.is_dir():
        return []
    return sorted(path.stem for path in ARTIFACTS.glob("*.json"))
def load_artifact(name: str) -> dict:
    path = artifact_path(name)
    if not path.is_file():
        raise FileNotFoundError(f"{name}: no artifact at {path}")
    return json.loads(path.read_text(encoding="utf-8"))
