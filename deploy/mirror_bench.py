#!/usr/bin/env python
"""Measure what the mirror pass costs, on the same scene and pose, with the reflection on and off.

A reflection is only expensive while the pane is on screen, and the two costs that matter are
different: the offscreen pass itself (extract + render + features) and how many frames it runs on.
Reporting milliseconds alone hides the second one, so this reads two traces the pass writes:

* [MIRROR_COST]  one line per 120 redraws: p50/p95 of extract, render, features, plus glass pixels.
* [MIRROR_FPS]   one line per 128 frames: frame time p50/p95 and how many of those frames redrew.

The pair is the judgement: the same walk is measured with the pane on screen (refreshing) and with
it behind the player (not refreshing), so the difference in frame time is the reflection's own cost
rather than whatever the scene costs by itself.

Usage:
    python tools/deploy/mirror_bench.py [--json build/mirror_bench.json] [--seconds 6]
Assumes a running preview client on the bridge port and a mirror at ANCHOR (see runbook).

The client window must be restored, not minimized: a minimized window renders at 10 fps, which
flattens every scenario to the same frame time and makes the measurement say nothing.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build"
CALL_TOOL = ROOT / "tools" / "mcpfabric" / "call-tool.mjs"
CONFIG = ROOT / "run" / "mcpfabricPreview" / "config" / "mcpfabric.config.json"
LOG = ROOT / "run" / "mcpfabricPreview" / "logs" / "latest.log"
FLAG = ROOT / "run" / "mcpfabricPreview" / "mirror_cost.flag"

ANCHOR = (1995, 200, 26)
PLAYER = "Dev"
GLASS = (ANCHOR[0] + 0.5, ANCHOR[1] + 0.9, ANCHOR[2] + 0.375)
FEET_Y = 200.0   # the floor the mirror stands on; a foot lower and the player sinks into it
AWAY = (ANCHOR[0] + 0.5, ANCHOR[1] + 0.9, ANCHOR[2] - 40.0)

COST = re.compile(
    r"\[MIRROR_COST\] refresh n=(?P<n>\d+) fps=(?P<fps>[\d.]+) glassPx=(?P<glass>\d+) "
    r"target=(?P<tw>\d+)x(?P<th>\d+) extract p50=(?P<xp50>[\d.]+)ms p95=(?P<xp95>[\d.]+)ms "
    r"render p50=(?P<rp50>[\d.]+)ms p95=(?P<rp95>[\d.]+)ms "
    r"features p50=(?P<fp50>[\d.]+)ms p95=(?P<fp95>[\d.]+)ms total avg=(?P<total>[\d.]+)ms")
FPS = re.compile(
    r"\[MIRROR_FPS\] frames=(?P<frames>\d+) refreshFrames=(?P<refresh>\d+) "
    r"frameMs p50=(?P<p50>[\d.]+) p95=(?P<p95>[\d.]+) fps p50=(?P<fps>[\d.]+) "
    r"glassPx=(?P<glass>\d+) target=(?P<tw>\d+)x(?P<th>\d+)")


def bridge(tool, arguments):
    env = dict(os.environ)
    env["MCPFABRIC_URL"] = env.get("MCPFABRIC_URL", "http://127.0.0.1:25612")
    if CONFIG.exists():
        env["MCPFABRIC_TOKEN"] = json.loads(CONFIG.read_text(encoding="utf-8"))["token"]
    handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(arguments, handle)
    handle.close()
    try:
        done = subprocess.run(["node", str(CALL_TOOL), tool, "@" + handle.name],
                              cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=300)
    finally:
        os.unlink(handle.name)
    text = done.stdout or ""
    marker = text.find("\nresult: ")
    if marker >= 0:
        payload = text[marker + len("\nresult: "):].strip().splitlines()[0]
        try:
            return json.loads(payload)
        except json.JSONDecodeError:
            return payload
    for _ in range(8):
        cut = text.rfind("\n{")
        if cut < 0:
            break
        try:
            return json.loads(text[cut + 1:])
        except json.JSONDecodeError:
            text = text[:cut]
    return {"text": text, "exitCode": done.returncode}


def script(code, timeout=300):
    answer = bridge("run_script", {"code": code, "timeoutSeconds": timeout})
    if isinstance(answer, dict) and "text" in answer and "MCP error" in str(answer["text"]):
        raise SystemExit("run_script failed: %s" % json.dumps(answer)[:400])
    return answer


def ensure_running():
    # A pause screen freezes the world: the level is not ticked, the reflection is never redrawn, and
    # every measurement below would describe a still image. Close it before measuring anything.
    answer = script("const s=await mc.call('screen.get',{});"
                    "const name=String(s && s.screen || 'none');"
                    "if (name==='pause' || name==='menu') { await mc.call('screen.close',{}); }"
                    "return name;")
    return answer


def place(x, z, look=GLASS):
    """Stand at (x, z) with the eyes at EYE_Y and look at a point; returns the settled pose."""
    answer = script("await mc.call('players.teleport',{player:'%s',x:%r,y:%r,z:%r});"
                    "await mc.call('control.lookAt',{x:%r,y:%r,z:%r});"
                    "await mc.sleep(350);"
                    "const s=await mc.call('player.getState',{});"
                    "return JSON.stringify({x:s.x,y:s.y,z:s.z,yaw:s.yaw,pitch:s.pitch});"
                    % (PLAYER, x, FEET_Y, z, look[0], look[1], look[2]))
    payload = answer.get("result") if isinstance(answer, dict) else None
    if isinstance(payload, str):
        payload = json.loads(payload)
    return payload or {}


def walk(seconds, look=GLASS, strafe=True):
    """Strafe back and forth without losing the pane, so the eye moves every frame."""
    rounds = max(1, int(seconds * 1000 / 150))
    code = ("const look={x:%r,y:%r,z:%r};"
            "for (let i=0;i<%d;i++){"
            " await mc.call('control.setInput', i%%2===0 ? {left:true,right:false,forward:false}"
            " : {left:false,right:true,forward:false});"
            " await mc.call('control.lookAt', look);"
            " await mc.sleep(150);"
            "}"
            "await mc.call('control.setInput',{left:false,right:false,forward:false,back:false});"
            "return 'ok';" % (look[0], look[1], look[2], rounds))
    if not strafe:
        code = ("const look={x:%r,y:%r,z:%r};"
                "for (let i=0;i<%d;i++){ await mc.call('control.lookAt', look); await mc.sleep(150); }"
                "return 'ok';" % (look[0], look[1], look[2], rounds))
    script(code)


def harvest(offset):
    with open(LOG, "rb") as handle:
        handle.seek(offset)
        text = handle.read().decode("utf-8", "replace")
    costs, frames = [], []
    for line in text.splitlines():
        match = COST.search(line)
        if match:
            costs.append({key: (float(value) if "." in value else int(value))
                          for key, value in match.groupdict().items()})
            continue
        match = FPS.search(line)
        if match:
            frames.append({key: (float(value) if "." in value else int(value))
                           for key, value in match.groupdict().items()})
    return costs, frames


def client_window():
    """Handle of the Minecraft window, or None when the game is not up (or not Windows)."""
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        found = []
        prototype = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def visit(handle, _):
            length = user32.GetWindowTextLengthW(handle)
            if length <= 0:
                return True
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(handle, buffer, length + 1)
            if "Minecraft" in buffer.value:
                found.append(handle)
            return True

        user32.EnumWindows(prototype(visit), 0)
        return found[0] if found else None
    except Exception:
        return None


def focus_client():
    """Bring the client to the foreground and report what Windows says has focus afterwards.

    A client that is not the active window renders at a capped 30 fps (vanilla limits the display
    rate that way), so a frame time measured in the background says nothing about the mirror. The
    alt-tap is the documented way for a non-foreground process to be granted SetForegroundWindow.
    """
    handle = client_window()
    if handle is None:
        return "no client window"
    import ctypes
    user32 = ctypes.windll.user32
    user32.ShowWindow(handle, 9)
    for _ in range(5):
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        user32.SetForegroundWindow(handle)
        time.sleep(0.2)
        if user32.GetForegroundWindow() == handle:
            return "focused"
    return foreground_title()


def minimize_client():
    handle = client_window()
    if handle is not None:
        import ctypes
        ctypes.windll.user32.ShowWindow(handle, 6)


def foreground_title():
    # Title of the window that has focus. A minimized or backgrounded client renders at a capped
    # frame rate, and every number after it would describe the cap rather than the mirror.
    """Report which window has focus, so a capped measurement cannot be mistaken for a cost."""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        handle = user32.GetForegroundWindow()
        length = user32.GetWindowTextLengthW(handle)
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(handle, buffer, length + 1)
        return buffer.value
    except Exception as error:  # not Windows, or no window layer at all
        return "unknown: %s" % error


def median(values):
    ordered = sorted(values)
    return ordered[len(ordered) // 2] if ordered else None


def summarise(name, costs, frames, pose):
    if not costs and not frames:
        return {"scenario": name, "pose": pose, "note": "no trace lines; is mirror_cost.flag present?"}
    summary = {"scenario": name, "pose": pose}
    if costs:
        summary.update({
            "redraws": sum(c["n"] for c in costs),
            "glassPx": int(median([c["glass"] for c in costs]) or 0),
            "target": "%dx%d" % (costs[-1]["tw"], costs[-1]["th"]),
            "extractMs": round(median([c["xp50"] for c in costs]), 2),
            "extractP95Ms": round(median([c["xp95"] for c in costs]), 2),
            "renderMs": round(median([c["rp50"] for c in costs]), 2),
            "featuresMs": round(median([c["fp50"] for c in costs]), 2),
            "passAvgMs": round(median([c["total"] for c in costs]), 2),
        })
    if frames:
        refresh_share = median([f["refresh"] / max(1, f["frames"]) for f in frames])
        summary.update({
            "frameP50Ms": round(median([f["p50"] for f in frames]), 2),
            "frameP95Ms": round(median([f["p95"] for f in frames]), 2),
            "fpsP50": round(median([f["fps"] for f in frames]), 1),
            "refreshShare": round(refresh_share, 2),
        })
    return summary


SCENARIOS = [
    # name, x, z, look point, strafe?
    ("near-move", 1995.5, 23.5, GLASS, True),
    ("near-still", 1995.5, 23.5, GLASS, False),
    ("far-move", 1995.5, 45.0, GLASS, True),
    ("edge-move", 1998.5, 25.0, GLASS, True),
    ("off-screen", 1995.5, 23.5, AWAY, True),
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", default=str(BUILD / "mirror_bench.json"))
    parser.add_argument("--seconds", type=float, default=6.0)
    parser.add_argument("--only", default=None, help="comma separated scenario names")
    options = parser.parse_args()
    BUILD.mkdir(exist_ok=True)
    if not FLAG.exists():
        print("mirror_cost.flag missing in %s: the traces are off, numbers would be empty" % FLAG.parent)

    wanted = set(options.only.split(",")) if options.only else None
    report = {"seconds": options.seconds, "scenarios": []}
    for name, x, z, look, strafe in SCENARIOS:
        if wanted and name not in wanted:
            continue
        focus_client()
        ensure_running()
        pose = place(x, z, look)
        time.sleep(0.6)
        offset = LOG.stat().st_size if LOG.exists() else 0
        walk(options.seconds, look, strafe)
        time.sleep(0.8)
        costs, frames = harvest(offset)
        summary = summarise(name, costs, frames, pose)
        summary["foreground"] = foreground_title()
        report["scenarios"].append(summary)
        print("%-11s %s" % (name, json.dumps(summary)))

    minimize_client()
    Path(options.json).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("\nreport: %s" % options.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
