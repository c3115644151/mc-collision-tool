"""Background solves: one job per block, the studio polls the list."""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time

from engine import project as project_paths
from pathlib import Path
from engine.studio.artifacts import artifact_path
from engine.studio.payload import index_blocks
from engine.studio import paths
from engine import project as project_paths
from engine.studio import artifacts

JOBS: dict[str, dict] = {}

JOBS_LOCK = threading.Lock()

def _drain(job: dict, proc: subprocess.Popen) -> None:
    assert proc.stdout is not None
    for line in proc.stdout:
        with JOBS_LOCK:
            job["log"] = (job["log"] + line)[-8000:]
    code = proc.wait()
    with JOBS_LOCK:
        job["done"] = True
        job["code"] = code
        job["status"] = "done" if code == 0 and artifact_path(job["name"]).is_file() else "failed"

SOLVE_MODES = {
    # 实测（41 element 的挂架件）：fast 3.8 s / 39 盒，exact 162.3 s / 89 盒。
    # 慢的那个买的是"空气暴露 0%"，不是"能跑"；默认给人快的那条，慢的显式选。
    "fast": ("贴合轮廓（秒级，允许斜体下方透气）", ["--allow-exposure"]),
    "exact": ("零空气暴露（分钟级，盒子更多）", []),
}

DEFAULT_MODE = "fast"

def solve_command(model: Path, out: Path, res: int, mode: str) -> list[str]:
    if mode not in SOLVE_MODES:
        raise ValueError(f"mode must be one of {sorted(SOLVE_MODES)}, got {mode!r}")
    return [sys.executable, "run.py", str(model), "--res", str(res), "--json", str(out),
            "--no-validate", *SOLVE_MODES[mode][1]]

def start_solve(source: str, name: str, res: int, mode: str = DEFAULT_MODE) -> dict:
    model = (paths.SOURCES / source).resolve()
    if not model.is_file():
        return {"error": f"no model at {model}"}
    return _launch(model, name, res, mode)

def start_solve_block(block_id: str, res: int, mode: str = DEFAULT_MODE) -> dict:
    """Solve from the block's own model, so an untouched block can be tuned without a .bbmodel path."""
    entry = index_blocks().get(block_id)
    if not entry:
        return {"error": f"{block_id}: not in the block index (run index-blocks)"}
    picked = solvable_model(entry)
    if not picked:
        return {"error": f"{block_id}: no model with its own elements"}
    model_id, path = picked
    result = _launch(path, block_id, res, mode)
    result["model"] = model_id
    return result

def _launch(model: Path, name: str, res: int, mode: str) -> dict:
    if mode not in SOLVE_MODES:
        return {"error": f"mode must be one of {sorted(SOLVE_MODES)}"}
    out = artifact_path(name)
    with JOBS_LOCK:
        for job in JOBS.values():
            if not job["done"] and job["name"] == name:
                return {"error": f"{name}: already solving", "job": job["id"]}
        job = {"id": uuid.uuid4().hex[:8], "name": name, "source": str(model), "res": res, "mode": mode,
               "started": time.time(), "done": False, "code": None, "status": "running", "log": ""}
        JOBS[job["id"]] = job
    cmd = solve_command(model, out, res, mode)
    proc = subprocess.Popen(cmd, cwd=str(TOOLS / "collision"), stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    job["pid"] = proc.pid
    threading.Thread(target=_drain, args=(job, proc), daemon=True).start()
    return {"job": job["id"], "name": name, "out": str(out)}

def jobs_payload() -> dict:
    with JOBS_LOCK:
        rows = []
        for job in JOBS.values():
            rows.append({key: job[key] for key in ("id", "name", "status", "code", "started", "done", "mode")}
                        | {"elapsed": round(time.time() - job["started"], 1),
                           "tail": job["log"][-1200:]})
        return {"jobs": sorted(rows, key=lambda row: row["started"], reverse=True)}
