#!/usr/bin/env python
"""Talk to the preview client: the bridge, posed screenshots, and the cost trace.

Every acceptance check goes through here, so the two things that used to make the run lie live in
one place: a pose is only read after the turn has been applied (a same-call read returns the
orientation from before it), and stillness is polled rather than assumed, because a teleport drops
the player a pixel or two before he stands.
"""
import importlib.util
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image

# A shared helper module is imported through its path, not through the tools root: these scripts run
# as plain files (python tools/deploy/mirror_check.py), and the tools root is not on sys.path there.
_spec = importlib.util.spec_from_file_location("mirror_view",
                                              Path(__file__).resolve().parent / "mirror_view.py")
view = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(view)
ANCHOR = view.ANCHOR

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build"
CALL_TOOL = ROOT / "tools" / "mcpfabric" / "call-tool.mjs"
CONFIG = ROOT / "run" / "mcpfabricPreview" / "config" / "mcpfabric.config.json"
LOG = ROOT / "run" / "mcpfabricPreview" / "logs" / "latest.log"
COST_FLAG = ROOT / "run" / "mcpfabricPreview" / "mirror_cost.flag"
TRACE_FLAG = ROOT / "run" / "mcpfabricPreview" / "mirror_debug.flag"

EYE = (1995.5, 201.62, 23.5)
PLAYER = "Dev"


def bridge(tool, arguments, image_out=None):
    env = dict(os.environ)
    env["MCPFABRIC_URL"] = env.get("MCPFABRIC_URL", "http://127.0.0.1:25612")
    if CONFIG.exists():
        env["MCPFABRIC_TOKEN"] = json.loads(CONFIG.read_text(encoding="utf-8"))["token"]
    if image_out:
        env["MCPFABRIC_IMAGE_OUT"] = str(image_out)
    handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(arguments, handle)
    handle.close()
    try:
        done = subprocess.run(
            ["node", str(CALL_TOOL), tool, "@" + handle.name],
            cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=180)
    finally:
        os.unlink(handle.name)
    text = done.stdout or ""
    # run_script answers with a status line and "result: <json>"; plain bridge tools answer with
    # the payload itself. The server also prints its capability banner, so both are found by marker.
    marker = text.find("\nresult: ")
    if marker >= 0:
        payload = text[marker + len("\nresult: "):].strip().splitlines()[0]
        try:
            value = json.loads(payload)
        except json.JSONDecodeError:
            return {"result": payload}
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                pass
        return {"result": value}
    for _ in range(8):
        cut = text.rfind("\n{")
        if cut < 0:
            break
        try:
            return json.loads(text[cut + 1:])
        except json.JSONDecodeError:
            text = text[:cut]
    # screenshot and friends answer with human text, not JSON.
    return {"text": text, "exitCode": done.returncode}


def script(code, timeout=180):
    answer = bridge("run_script", {"code": code, "timeoutSeconds": timeout})
    if "result" not in answer:
        raise SystemExit("run_script produced no result: %s" % json.dumps(answer)[:400])
    return answer


def refresh_share(offset):
    """Fraction of frames that redrew the reflection, in the windows logged since offset."""
    if not LOG.exists():
        return None
    with open(LOG, "rb") as handle:
        handle.seek(offset)
        text = handle.read().decode("utf-8", "replace")
    shares = []
    for line in text.splitlines():
        if "[MIRROR_FPS] frames=" not in line:
            continue
        try:
            tail = line.split("[MIRROR_FPS]")[1]
            frames = int(tail.split("frames=")[1].split()[0])
            refreshed = int(tail.split("refreshFrames=")[1].split()[0])
        except (IndexError, ValueError):
            continue
        if frames:
            shares.append(refreshed / float(frames))
    if not shares:
        return None
    shares.sort()
    return shares[len(shares) // 2]


def shot(name):
    path = BUILD / ("mirror_check_%s.png" % name)
    bridge("screenshot", {}, image_out=path)
    return np.asarray(Image.open(path).convert("RGB")).astype(int)


def teleport(x, z, look=(ANCHOR[0] + 0.5, ANCHOR[1] + 0.9, ANCHOR[2] + 0.375)):
    """Put the player at (x, z) looking at the glass; returns the yaw/pitch the game settled on."""
    # The turn is applied over the following ticks; reading the pose in the same call reported the
    # orientation from before it, and every projected box was then computed for a camera the player
    # was no longer using (the pane was drawn somewhere else on screen).
    answer = script("await mc.call('players.teleport',{player:'%s',x:%r,y:%r,z:%r});"
                    "await mc.call('control.lookAt',{x:%r,y:%r,z:%r});"
                    "await mc.sleep(350);"
                    "const s=await mc.call('player.getState',{});"
                    "return JSON.stringify({x:s.x,y:s.y,z:s.z,yaw:s.yaw,pitch:s.pitch});"
                    % (PLAYER, x, EYE[1] - 1.62, z, look[0], look[1], look[2]))
    payload = answer.get("result")
    if isinstance(payload, str):
        payload = json.loads(payload)
    if not payload or "yaw" not in payload:
        raise SystemExit("teleport did not report a camera pose: %s" % answer)
    return float(payload["yaw"]), float(payload["pitch"])


def settle(tolerance=1.0e-3, tries=25):
    """Wait until the player's own pose stops changing.

    A teleport drops him a pixel or two onto the floor, and two "still" frames taken while he is
    still settling differ by more than any sub-pixel reuse ever would - the judge then reports
    shivering that was the test jumping the gun. Poll instead of sleeping a fixed time.
    """
    previous = None
    for _ in range(tries):
        answer = script("const s=await mc.call('player.getState',{});"
                        "return JSON.stringify({x:s.x,y:s.y,z:s.z,yaw:s.yaw,pitch:s.pitch});")
        pose = answer.get("result")
        if isinstance(pose, str):
            pose = json.loads(pose)
        if not isinstance(pose, dict) or "x" not in pose:
            return False
        current = (pose["x"], pose["y"], pose["z"], pose["yaw"], pose["pitch"])
        if previous is not None and all(abs(a - b) < tolerance for a, b in zip(current, previous)):
            return True
        previous = current
        time.sleep(0.1)
    return False
