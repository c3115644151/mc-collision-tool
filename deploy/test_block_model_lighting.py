#!/usr/bin/env python3
"""Fail if any custom block model disables vanilla shading without a mask exception."""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))


import json
from pathlib import Path

from engine.project import ROOT, artwork_root, block_models

try:
    MODEL_ROOT = block_models()
except SystemExit:
    print("no mod project in this checkout (gradle.properties / MC_MOD_ID): nothing to audit")
    raise SystemExit(0)
models = sorted(MODEL_ROOT.rglob("*.json")) if MODEL_ROOT.is_dir() else []
if not models:
    print(f"no block models at {MODEL_ROOT}: nothing to audit")
    raise SystemExit(0)
EXCEPTIONS = artwork_root() / "index" / "model_lighting_exceptions.json"
overrides = json.loads(EXCEPTIONS.read_text(encoding="utf-8")) if EXCEPTIONS.exists() else {}
issues = []
for path in models:
    data = json.loads(path.read_text(encoding="utf-8"))
    relative = path.relative_to(MODEL_ROOT).as_posix()
    override = overrides.get(relative, {})
    expected_ao = override.get("ambientocclusion", True)
    if expected_ao is False and data.get("ambientocclusion") is not False:
        issues.append(f"{relative}: documented mask requires ambientocclusion=false")
    elif expected_ao is not False and data.get("ambientocclusion") is False:
        issues.append(f"{relative}: ambientocclusion=false has no documented mask exception")

    element_overrides = override.get("elements", {})
    whole_model_shade = override.get("shade", True)
    for index, element in enumerate(data.get("elements", [])):
        expected_shade = element_overrides.get(str(index), {}).get("shade", whole_model_shade)
        if expected_shade is False and element.get("shade") is not False:
            issues.append(f"{relative}: mask exception requires element {index} shade=false")
        elif expected_shade is not False and element.get("shade") is False:
            issues.append(f"{relative}: element {index} shade=false has no documented mask exception")

assert not issues, "\n".join(issues)
minimum = int(overrides.get("min_models", 0) or 0)
assert len(models) >= minimum, f"Lighting audit covers only {len(models)} of {minimum} expected block models"
print(f"Block-model lighting verified: {len(models)} models use vanilla AO/face shading or documented mask exceptions.")
