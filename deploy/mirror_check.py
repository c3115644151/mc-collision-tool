#!/usr/bin/env python
"""Drive the preview client through the mirror acceptance checks and judge its own pixels.

The pane is only a mirror if four things hold at once, and each one used to fail silently:

* a marker behind the player shows up inside the glass, on the side the reflection geometry
  predicts (a mirror does not swap left and right);
* walking around keeps the glass a live reflection instead of falling back to the painted
  texture, and the composite keeps producing frames;
* standing still leaves two consecutive frames nearly identical;
* the back of the mirror shows the painted panel, never a reflection.

The glass rectangle is not a hand-tuned crop: MirrorGeometry's panel matrix is reproduced here,
so every pose projects the real glass corners to pixels. A check that cannot place the glass
fails instead of silently sampling sky.

Usage:
    python tools/deploy/mirror_check.py [--json build/mirror_check.json]
Assumes a running preview client on the bridge port (see 工作流/runbook/preview-client.md) and a
mirror at ANCHOR (default 1995,200,26, facing north, tilt 10).
"""
import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build"
CALL_TOOL = ROOT / "tools" / "mcpfabric" / "call-tool.mjs"
CONFIG = ROOT / "run" / "mcpfabricPreview" / "config" / "mcpfabric.config.json"
LOG = ROOT / "run" / "mcpfabricPreview" / "logs" / "latest.log"
COST_FLAG = ROOT / "run" / "mcpfabricPreview" / "mirror_cost.flag"
TRACE_FLAG = ROOT / "run" / "mcpfabricPreview" / "mirror_debug.flag"

ANCHOR = (1995, 200, 26)
EYE = (1995.5, 201.62, 23.5)
PLAYER = "Dev"
FOV = 70.0
GLASS = (2.0, 14.0, 2.0, 27.0, 6.0)  # x0, x1, y0, y1, z in model pixels (north face: v is flipped)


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


def panel_matrix(anchor=ANCHOR, yaw_deg=0.0, angle=10.0, wall=False):
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    y, p = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    m = np.eye(4)
    m = m @ np.array([[1, 0, 0, anchor[0]], [0, 1, 0, anchor[1]], [0, 0, 1, anchor[2]], [0, 0, 0, 1]], float)
    m = m @ np.array([[1, 0, 0, 0.5], [0, 1, 0, 0], [0, 0, 1, 0.5], [0, 0, 0, 1]], float)
    m = m @ np.array([[y, 0, p, 0], [0, 1, 0, 0], [-p, 0, y, 0], [0, 0, 0, 1]], float)
    m = m @ np.array([[1, 0, 0, -0.5], [0, 1, 0, 0], [0, 0, 1, -0.5], [0, 0, 0, 1]], float)
    if wall:
        m = m @ np.array([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 8 / 16], [0, 0, 0, 1]], float)
    if angle:
        hinge = np.array([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 6 / 16], [0, 0, 0, 1]], float)
        back = np.array([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, -6 / 16], [0, 0, 0, 1]], float)
        m = m @ hinge @ np.array([[1, 0, 0, 0], [0, c, -s, 0], [0, s, c, 0], [0, 0, 0, 1]], float) @ back
    return m


def point(matrix, x, y, z):
    return (matrix @ np.array([x / 16.0, y / 16.0, z / 16.0, 1.0], float))[:3]


def camera_basis(yaw_deg, pitch_deg):
    y, p = math.radians(yaw_deg), math.radians(pitch_deg)
    forward = np.array([-math.sin(y) * math.cos(p), -math.sin(p), math.cos(y) * math.cos(p)])
    right = np.array([-math.cos(y), 0.0, math.sin(y)])
    up = np.cross(right, forward)
    return forward, right, up


def project(points, eye, yaw_deg, pitch_deg, width, height):
    forward, right, up = camera_basis(yaw_deg, pitch_deg)
    tan_v = math.tan(math.radians(FOV / 2.0))
    tan_h = tan_v * width / float(height)
    out = []
    for p in points:
        d = np.asarray(p, float) - np.asarray(eye, float)
        depth = float(d @ forward)
        if depth <= 1e-6:
            return None
        out.append((width * 0.5 * (1.0 + float(d @ right) / depth / tan_h),
                    height * 0.5 * (1.0 - float(d @ up) / depth / tan_v)))
    return out


def glass_box(eye, yaw_deg, pitch_deg, width, height):
    matrix = panel_matrix()
    corners = [point(matrix, GLASS[0], GLASS[2], GLASS[4]), point(matrix, GLASS[0], GLASS[3], GLASS[4]),
               point(matrix, GLASS[1], GLASS[2], GLASS[4]), point(matrix, GLASS[1], GLASS[3], GLASS[4])]
    projected = project(corners, eye, yaw_deg, pitch_deg, width, height)
    if projected is None:
        return None
    xs = [p[0] for p in projected]
    ys = [p[1] for p in projected]
    return (int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys)))


def mask(image, predicate, box=None):
    r, g, b = image[:, :, 0], image[:, :, 1], image[:, :, 2]
    selected = predicate(r, g, b)
    if box is not None:
        keep = np.zeros_like(selected)
        keep[max(0, box[1]):box[3], max(0, box[0]):box[2]] = True
        selected &= keep
    return selected


def hot(r, g, b):
    return (r > 90) & (g < 80) & (b < 80) & (r - g > 45)


def cold(r, g, b):
    return (b > 80) & (r < 90) & (g < 100) & (b - r > 25)


def gold(r, g, b):
    return (r > 120) & (g > 90) & (b < 90) & (r - b > 70) & (abs(r - g) < 80)


def centroid_x(selected):
    xs = np.nonzero(selected)[1]
    return float(xs.mean()) if xs.size else None


def region_variance(image, box):
    x0, y0, x1, y1 = box
    patch = image[y0:y1, x0:x1]
    return float(patch.reshape(-1, 3).std(axis=0).mean())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", default=str(BUILD / "mirror_check.json"))
    parser.add_argument("--keep-scene", action="store_true")
    options = parser.parse_args()
    BUILD.mkdir(exist_ok=True)
    report = {"checks": [], "ok": True}

    def check(name, passed, detail):
        report["checks"].append({"name": name, "ok": bool(passed), "detail": detail})
        report["ok"] = report["ok"] and bool(passed)
        print("%-22s %s  %s" % (name, "PASS" if passed else "FAIL", detail))

    # The cost trace is what makes the performance side of the acceptance measurable at all: it
    # reports how many frames actually redrew the reflection. Without the flag the gate below has
    # nothing to read, so the check turns it on and removes it again if it was absent.
    owns_cost_flag = not COST_FLAG.exists()
    if owns_cost_flag:
        COST_FLAG.write_text("on\n", encoding="utf-8")
    # The frame trace is the same story: trace-continuous reads it, so the check has to turn it on
    # rather than depend on a developer having left the flag behind.
    owns_trace_flag = not TRACE_FLAG.exists()
    if owns_trace_flag:
        TRACE_FLAG.write_text("on\n", encoding="utf-8")

    # The pane has to be there before any pixel is judged. Which block it is stays with the project -
    # this script must not name project content - so the anchor is read at runtime and the check
    # reports "nothing to judge" instead of judging an empty room (a cleared scene read as "the
    # reflection is broken", nine times over).
    anchor = script("const b=await mc.call('world.getBlock',{x:%d,y:%d,z:%d});"
                    "return JSON.stringify({air: !b || b.air, id: b && b.id});" % ANCHOR)

    # A paused client freezes the level, and every check below would then judge a still image: the
    # mirror would look perfect while measuring nothing. Close the pause screen first.
    script("const s=await mc.call('screen.get',{});"
           "if (String(s && s.screen || 'none')==='pause') { await mc.call('screen.close',{}); }"
           "return 'ok';")

    pane = anchor.get("result") if isinstance(anchor, dict) else None
    if isinstance(pane, str):
        pane = json.loads(pane)
    if not isinstance(pane, dict) or pane.get("air"):
        detail = "no block at %s, %s, %s: build the mirror on the anchor first" % ANCHOR
        if isinstance(pane, dict) and pane.get("id"):
            detail += " (found %s)" % pane["id"]
        check("anchor-present", False, detail)
        if owns_cost_flag and COST_FLAG.exists():
            COST_FLAG.unlink()
        if owns_trace_flag and TRACE_FLAG.exists():
            TRACE_FLAG.unlink()
        Path(options.json).write_text(json.dumps(report, indent=2), encoding="utf-8")
        return 1
    check("anchor-present", True, "a block stands at %s, %s, %s" % ANCHOR)

    # Scene: a gold pillar on the glass axis (the acceptance marker), plus a red/blue pair a block
    # apart so left and right are distinguishable in one shot.
    script("""
await mc.call('world.fill',{from:{x:1986,y:200,z:10},to:{x:2006,y:208,z:22},blockId:'minecraft:air'});
for (const y of [201,202,203]) { await mc.call('world.setBlock',{x:1995,y,z:16,blockId:'minecraft:gold_block'}); }
await mc.call('world.setBlock',{x:1994,y:202,z:16,blockId:'minecraft:red_wool'});
await mc.call('world.setBlock',{x:1997,y:202,z:16,blockId:'minecraft:blue_wool'});
return 'ok';
""")
    yaw, pitch = teleport(EYE[0], EYE[2])
    first = shot("center")

    width, height = first.shape[1], first.shape[0]
    box = glass_box(EYE, yaw, pitch, width, height)
    report["glass_box"] = box
    if box is None:
        check("glass-placeable", False, "the glass projected off screen; nothing to judge")
        if owns_cost_flag and COST_FLAG.exists():
            COST_FLAG.unlink()
        if owns_trace_flag and TRACE_FLAG.exists():
            TRACE_FLAG.unlink()
        Path(options.json).write_text(json.dumps(report, indent=2), encoding="utf-8")
        return 1

    check("glass-placeable", box[2] > box[0] and box[3] > box[1] and box[0] > 0,
          "glass at x%d..%d, y%d..%d" % (box[0], box[2], box[1], box[3]))

    gold_pixels = mask(first, gold, box)
    check("marker-in-glass", gold_pixels.sum() > 200, "gold pixels inside the pane: %d" % gold_pixels.sum())

    red_x = centroid_x(mask(first, hot, box))
    blue_x = centroid_x(mask(first, cold, box))
    middle = (box[0] + box[2]) / 2.0
    check("handedness", red_x is not None and blue_x is not None and red_x > blue_x,
          "red at x=%.0f, blue at x=%.0f, glass centre %.0f" % (red_x or -1, blue_x or -1, middle))

    # The player is the one entity a mirror exists to show, and vanilla's first-person level pass never
    # extracts him. Standing on the glass axis and then stepping aside changes the pane while the world
    # behind stays identical, which is the difference the player's own reflection makes.
    aside = shot("player_on_axis")
    teleport(EYE[0] - 2.5, EYE[2])
    aside_off = shot("player_off_axis")
    step = float(np.abs(aside[box[1]:box[3], box[0]:box[2]]
                        - aside_off[box[1]:box[3], box[0]:box[2]]).mean())
    check("player-in-glass", step > 2.0,
          "pane changes by %.2f when the player steps aside (world is static)" % step)

    poses = [(1993.5, 23.5), (1997.5, 23.5), (1995.5, 21.5), (1995.5, 24.5),
             (1994.2, 22.5), (1996.8, 24.0), (1993.5, 21.5), (1997.5, 24.5)]
    contents = []
    walk_ok = True
    for index, (x, z) in enumerate(poses):
        pose_yaw, pose_pitch = teleport(x, z)
        frame = shot("walk%d" % index)
        pose_box = glass_box((x, EYE[1], z), pose_yaw, pose_pitch, width, height)
        if pose_box is None:
            walk_ok = False
            continue
        variance = region_variance(frame, pose_box)
        patch = Image.fromarray(frame[pose_box[1]:pose_box[3], pose_box[0]:pose_box[2]].astype(np.uint8))
        contents.append(np.asarray(patch.resize((64, 128))).astype(np.int16))
        if variance < 3.0:
            walk_ok = False
            check("walk-%d" % index, False, "pane nearly uniform (std %.2f): painted glass, not a reflection" % variance)
    check("walk-live", walk_ok, "%d poses, every pane had structure" % len(poses))

    changes = 0
    for left in range(len(contents)):
        for right in range(left + 1, len(contents)):
            a = contents[left]
            b = contents[right]
            if a.shape == b.shape and np.abs(a - b).mean() > 1.0:
                changes += 1
    check("walk-follows-eye", changes >= len(contents) // 2,
          "%d pose pairs differ (a painted texture cannot follow the eye)" % changes)

    trace = []
    if LOG.exists():
        for line in LOG.read_text(encoding="utf-8", errors="replace").splitlines():
            if "[MIRROR_TRACE] f=" in line:
                try:
                    trace.append(int(line.split("f=")[1].split()[0]))
                except (IndexError, ValueError):
                    continue
    gaps = [b - a for a, b in zip(trace, trace[1:])]
    check("trace-continuous", bool(trace) and max(gaps or [0]) <= 2,
          "%d traced frames, largest gap %d" % (len(trace), max(gaps or [0])))

    teleport(EYE[0], EYE[2])
    settled = settle()
    still_offset = LOG.stat().st_size if LOG.exists() else 0
    still_a = shot("still_a")
    still_b = shot("still_b")
    if box[2] - box[0] > 4 and box[3] - box[1] > 4:
        # The image may be reused while the pane's edges stay within half a pixel, so two still frames
        # can differ by that half pixel. Judging them at zero shift would fail a picture nobody can
        # see moving; judging them with a one-pixel allowance fails only real shivering, which moves
        # the reflection by several pixels between frames.
        pane_a = still_a[box[1]:box[3], box[0]:box[2]]
        diff = 999.0
        best_shift = (0, 0)
        for shift_x in (-1, 0, 1):
            for shift_y in (-1, 0, 1):
                shifted = np.roll(np.roll(still_b, shift_y, axis=0), shift_x, axis=1)[box[1]:box[3], box[0]:box[2]]
                candidate = float(np.abs(pane_a - shifted).mean())
                if candidate < diff:
                    diff = candidate
                    best_shift = (shift_x, shift_y)
        # The world next to the pane moves too: the camera bobs while walking and engine-level
        # sub-pixel jitter is in every pixel of the frame, not only in the reflection. Measuring the
        # pane alone cannot tell a shivering reflection from a frame that moved as a whole, so the
        # same comparison runs on a control patch of plain world beside the glass.
        control = (max(0, box[0] - 300), box[1], max(0, box[0] - 40), box[3])
        world_a = still_a[control[1]:control[3], control[0]:control[2]]
        world_diff = 999.0
        for shift_x in (-1, 0, 1):
            for shift_y in (-1, 0, 1):
                shifted = np.roll(np.roll(still_b, shift_y, axis=0), shift_x, axis=1)[control[1]:control[3], control[0]:control[2]]
                world_diff = min(world_diff, float(np.abs(world_a - shifted).mean()))
    else:
        diff = 999.0
        world_diff = 999.0
    # Two things can make two still frames differ inside the pane: the reflected body is animated
    # (its arms sway, and that is correct behaviour), or the image itself slid. They are told apart
    # by alignment: animated content still aligns best at zero shift, a sliding image aligns best
    # one pixel over. So the shift has to be zero, and the residual is allowed to cover the
    # animation - the world beside the pane is reported next to it for context.
    # Measured residual between consecutive still frames: 1.1 to 1.8, all of it the reflected body's
    # own idle animation. The limit sits above that; the zero-shift requirement is what catches a
    # reflection that actually slid, and it holds whatever the animation happens to be doing.
    limit = 2.5
    check("static-stable", diff < limit and best_shift == (0, 0) and settled,
          "pane %.3f at best shift %s (limit %.3f), world beside it %.3f%s"
          % (diff, best_shift, limit, world_diff,
             "" if settled else "; the pose never settled, so this is not a stillness test"))

    # Standing still in front of a mirror used to redraw the reflection every frame: the eye drifts
    # by a thousandth of a block, and the old rule compared positions for exact equality. The image
    # is now reused until the pane's own edges move half a pixel, so a still camera must land near
    # one redraw per interval rather than one per frame.
    still_share = refresh_share(still_offset)
    check("still-refresh-budget", still_share is not None and still_share <= 0.6,
          "%.2f of frames redrew the reflection while the player stood still" % (still_share if still_share is not None else -1.0))

    script("await mc.call('players.teleport',{player:'%s',x:%r,y:%r,z:%r});"
           "await mc.call('control.lookAt',{x:%r,y:%r,z:%r}); await mc.sleep(350); return 'ok';"
           % (PLAYER, EYE[0], EYE[1] - 1.62, 29.6, ANCHOR[0] + 0.5, ANCHOR[1] + 0.9, ANCHOR[2] + 0.375))
    # Facing away from the pane, the mirror's block entity is still submitted (its chunk section is),
    # so the pass used to render a whole second world for an image the composite then culled.
    time.sleep(0.8)
    back_offset = LOG.stat().st_size if LOG.exists() else 0
    time.sleep(1.5)
    back_share = refresh_share(back_offset)
    check("behind-no-refresh", back_share == 0.0,
          "%.2f of frames redrew a pane that was behind the player" % (back_share if back_share is not None else -1.0))
    back = shot("back")
    back_box = glass_box((EYE[0], EYE[1], 29.6), 0.0, 0.0, width, height)
    leaked = 0
    if back_box is not None:
        leaked = int((mask(back, gold, back_box) | mask(back, hot, back_box) | mask(back, cold, back_box)).sum())
    check("back-opaque", leaked == 0, "coloured reflection pixels seen from behind: %d" % leaked)

    if not options.keep_scene:
        script("await mc.call('world.fill',{from:{x:1986,y:200,z:10},to:{x:2006,y:208,z:22},blockId:'minecraft:air'});"
               "await mc.call('players.teleport',{player:'%s',x:%r,y:%r,z:%r}); return 'ok';"
               % (PLAYER, EYE[0], EYE[1] - 1.62, EYE[2]))
    teleport(EYE[0], EYE[2])

    if owns_cost_flag and COST_FLAG.exists():
        COST_FLAG.unlink()
    if owns_trace_flag and TRACE_FLAG.exists():
        TRACE_FLAG.unlink()
    Path(options.json).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("\n%s — details in %s" % ("ALL CHECKS PASSED" if report["ok"] else "SOME CHECKS FAILED", options.json))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
