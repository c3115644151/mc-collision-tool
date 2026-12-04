#!/usr/bin/env python3
"""Compare the studio's own renderer against the quads Minecraft baked.

The studio packs its own atlas and draws triangles itself; the game bakes quads into a shared atlas.
Neither of those differences is the model, so both sides are reduced to the same unit: positions in
block pixels, and uv as a texel inside the quad's own sprite. If those two sets match, the viewport
is showing the model, not an interpretation of it.

Golden side: {@code build/index/quads_runtime.json}, written by QuadDumpClient
({@code runClient -Dquaddump=build/index/quads_runtime.json}, property name set by your project).

Usage:
  python -m mcmodel quad-parity [--golden PATH] [--only a,b] [--verbose]
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_TOOLS_ROOT = _Path(__file__).resolve().parents[1]
if str(_TOOLS_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS_ROOT))


import hashlib
import json
import sys
from pathlib import Path

from PIL import Image

from engine import mesh as block_mesh
from engine import project as project_paths
from engine.project import resolve_texture

POS_TOLERANCE = 0.01      # 块像素
TEXEL_TOLERANCE = 1.0     # 纹素


def load_golden(path: Path | None = None) -> dict:
    path = path or project_paths.ROOT / "build/index/quads_runtime.json"
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sprite_size(ref: str) -> tuple[float, float]:
    """The size the game sees, not the size the file has.

    An animated texture is a strip on disk and a single frame to the game (sprite.contents() reports
    the frame). Comparing against the raw 64x576 strip scaled every uv by the frame count, which
    looked exactly like a renderer bug on every animated model.
    """
    path = resolve_texture(project_paths.ROOT, ref)
    if path is None or not Path(path).is_file():
        return (0.0, 0.0)
    image = block_mesh.texture_image(Path(path))
    return (float(image.width), float(image.height))


def studio_quads(block: str, state: str) -> list[dict]:
    """Studio quads in the comparison unit: block pixels + texels of each quad's own sprite."""
    mesh = block_mesh.build_block_mesh(block, state)
    out: list[dict] = []
    sizes: dict[str, tuple[float, float]] = {}
    for quad in mesh.get("quads") or []:
        ref = quad.get("texture")
        rect = quad.get("rect")
        atlas = quad.get("atlas")
        if not ref or not rect or not atlas:
            continue
        width, height = sizes.setdefault(ref, sprite_size(ref))
        if width == 0 or height == 0:
            continue
        aw, ah = atlas
        rx, ry, rw, rh = rect
        texels = []
        for u, v in quad["uv"]:
            fx = (u * aw - rx) / rw if rw else 0.0
            fy = (v * ah - ry) / rh if rh else 0.0
            texels.append([fx * width, fy * height])
        out.append({"sprite": ref, "pos": quad["pos"], "texel": texels,
                    "mirror": bool(quad.get("mirror"))})
    return out


def _dist(a, b) -> float:
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]), abs(a[2] - b[2]))


def _texel_error(golden: dict, candidate: dict) -> float:
    """Worst per-vertex texel difference, pairing vertices by position (order is not a contract)."""
    worst = 0.0
    for vertex in range(4):
        nearest = min(range(4), key=lambda v: _dist(candidate["pos"][v], golden["pos"][vertex]))
        got = candidate["texel"][nearest]
        want = golden["texel"][vertex]
        worst = max(worst, abs(got[0] - want[0]), abs(got[1] - want[1]))
    return worst


def match(golden: dict, studio: list[dict]) -> int | None:
    """Index of the studio quad that is the same quad, or None.

    Vertex order is not part of the contract: the game re-calculates winding for rotated elements,
    and the studio keeps the source order. Two coincident faces with different texture windows are a
    real case (a model can stack them), so a candidate is picked by position *and* uv -- taking the
    first position match pairs the twins the wrong way round and reports a uv error that is not one.
    """
    best = None
    best_key = None
    for index, candidate in enumerate(studio):
        if candidate.get("_used") or candidate.get("mirror"):
            # 平面元素会多画一层反向孪生；孪生与本体位置/纹素完全相同，拿它配对会把
            # 朝向反过来读成"渲染错了"。孪生只用于显示，不参与对拍。
            continue
        if len(candidate["pos"]) != 4:
            continue
        position_error = max(min(_dist(candidate["pos"][vertex], golden["pos"][other]) for other in range(4))
                             for vertex in range(4))
        if position_error > POS_TOLERANCE:
            continue
        texel_error = _texel_error(golden, candidate)
        # 两块面位置和 uv 完全相同时（零厚板子的两面、两条重合的装饰面），配对必须顺带挑
        # 朝向一致的那一块：只按位置取第一个会把"正反两面"配错，报出一条根本不存在的绕序差异。
        winding_bad = not _winding_agrees(golden, candidate)
        key = (winding_bad, texel_error > TEXEL_TOLERANCE, round(texel_error, 3),
               round(position_error, 6))
        if best_key is None or key < best_key:
            best, best_key = index, key
    return best


def _normal(pos: list) -> tuple[float, float, float]:
    """Signed normal of the ordered vertex ring.

    Position and uv say where a quad is and what it samples; they say nothing about which side is
    the front. Minecraft culls back faces, so a quad wound the other way is drawn on the *other*
    side: same numbers, different picture. That is exactly the party-lights shell -- its cage faces
    matched the game on position and texel while the viewport showed the lit core through the cage.
    """
    ax = [pos[1][i] - pos[0][i] for i in range(3)]
    bx = [pos[2][i] - pos[0][i] for i in range(3)]
    cross = (ax[1] * bx[2] - ax[2] * bx[1],
             ax[2] * bx[0] - ax[0] * bx[2],
             ax[0] * bx[1] - ax[1] * bx[0])
    length = (cross[0] ** 2 + cross[1] ** 2 + cross[2] ** 2) ** 0.5
    if length < 1e-9:
        return (0.0, 0.0, 0.0)
    return (cross[0] / length, cross[1] / length, cross[2] / length)


def _winding_agrees(golden: dict, candidate: dict) -> bool:
    a = _normal(golden["pos"])
    b = _normal(candidate["pos"])
    dot = a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
    # 退化面（零面积）没有朝向，不参与判定。
    return dot >= -0.5


def _signature(quad: dict) -> tuple:
    """What makes two quads indistinguishable: where they are, and which texels they sample."""
    return (tuple(sorted(tuple(round(c, 2) for c in point) for point in quad["pos"])),
            tuple(sorted(tuple(round(c, 2) for c in texel) for texel in quad["texel"])))

def compare_variant(block: str, variant: dict, verbose: bool = False) -> dict:
    state = variant["state"]
    studio = studio_quads(block, state)
    for quad in studio:
        quad["_used"] = False
    golden = variant.get("quads") or []
    missing = 0
    texel_errors = 0
    winding_errors = 0
    worst = 0.0
    for quad in golden:
        index = match(quad, studio)
        if index is None:
            missing += 1
            if verbose:
                print(f"  missing {block} {state} {quad['dir']} {quad['sprite']} {quad['pos']}")
            continue
        candidate = studio[index]
        candidate["_used"] = True
        if not _winding_agrees(quad, candidate):
            winding_errors += 1
            if verbose:
                print(f"  winding {block} {state} {quad['dir']} {quad['sprite']}")
        # uv 与顶点一起比：同一个顶点上的 texel 才算同一块贴图区域。
        delta = _texel_error(quad, candidate)
        worst = max(worst, delta)
        if delta > TEXEL_TOLERANCE:
            texel_errors += 1
            if verbose:
                print(f"  texel {block} {state} {quad['dir']} want {quad['texel']} got {candidate['texel']}")
    matched_signatures = {_signature(studio[index]) for index in range(len(studio)) if studio[index]["_used"]}
    extra = sum(1 for quad in studio
                if not quad["_used"] and not quad.get("mirror")
                and _signature(quad) not in matched_signatures)
    return {"block": block, "state": state, "golden": len(golden), "studio": len(studio),
            "missing": missing, "texel": texel_errors, "winding": winding_errors,
            "extra": extra, "worst_texel": round(worst, 3)}


def run(golden: dict, only: list[str] | None = None, verbose: bool = False) -> dict:
    problems: list[dict] = []
    blocks = golden.get("blocks") or {}
    if only:
        wanted = set(only)
        blocks = {name: value for name, value in blocks.items() if name in wanted or
                  f"{golden.get('namespace')}:{name}" in wanted}
    checked = 0
    uncovered: list[dict] = []
    for block, entry in sorted(blocks.items()):
        for variant in entry.get("variants") or []:
            checked += 1
            if not block_mesh.state_covered(block, variant["state"]):
                # 状态在 blockstate 里没有条目 → 游戏给的是 missing model。这是资源缺口，不是渲染差异。
                uncovered.append({"block": block, "state": variant["state"],
                                  "golden": len(variant.get("quads") or [])})
                continue
            result = compare_variant(block, variant, verbose)
            if result["missing"] or result["texel"] or result["winding"] or result["extra"]:
                problems.append(result)
    return {"checked": checked, "blocks": len(blocks), "problems": problems,
            "uncovered": uncovered, "golden_namespace": golden.get("namespace")}


# ── 参考指纹：让 CI 在没有游戏的情况下也能验渲染 ────────────────────────────────────────
# 一场对拍需要 14 MB 的 BakedQuad 转储，CI 里跑不出客户端。把每个状态的四边形折算成一个
# 指纹（位置 + 纹素排序后的 sha1）后只剩几 KB，足以在每次改动资源或生成器时报警。

def canonical(quads: list[dict]) -> str:
    """A quad set as one hash: position and texel, rounded the same way the comparator compares.

    用集合而不是列表：两块完全相同的面（模型自己叠了一片）在原版里可能只出现一次，
    计数差一块并不代表画错。四舍五入到 0.05 px / 0.5 纹素，比容差更粗，避免浮点误差来回红。
    """
    items = set()
    for quad in quads:
        points = tuple(sorted(tuple(round(float(c) / 0.1) * 0.1 for c in point) for point in quad["pos"]))
        texels = tuple(sorted(tuple(round(float(c) / 0.5) * 0.5 for c in texel[:2]) for texel in quad["texel"]))
        items.add((points, texels))
    return hashlib.sha1(json.dumps(sorted(items), sort_keys=True).encode("utf-8")).hexdigest()


def write_reference(golden: dict, path: Path, only: list[str] | None = None) -> dict:
    """Freeze the game quads into a small fingerprint file."""
    blocks = golden.get("blocks") or {}
    if only:
        blocks = {name: value for name, value in blocks.items() if name in only}
    entries = []
    for block, entry in sorted(blocks.items()):
        for variant in entry.get("variants") or []:
            quads = variant.get("quads") or []
            entries.append({"block": block, "state": variant["state"], "count": len(quads),
                            "sha1": canonical(quads)})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"namespace": golden.get("namespace"), "entries": entries},
                               ensure_ascii=False, indent=1), encoding="utf-8")
    return {"entries": len(entries), "path": str(path)}


def compare_reference(path: Path) -> dict:
    """Recompute the studio side and compare fingerprints; no game dump needed."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    drifted = []
    skipped = []
    for entry in data.get("entries") or []:
        block, state = entry["block"], entry["state"]
        if not block_mesh.state_covered(block, state):
            skipped.append(entry)
            continue
        quads = [quad for quad in studio_quads(block, state) if not quad.get("mirror")]
        got = canonical(quads)
        if got != entry["sha1"] or len(quads) != entry["count"]:
            drifted.append({"block": block, "state": state, "want": entry["sha1"],
                            "got": got, "wantCount": entry["count"], "gotCount": len(quads)})
    return {"checked": len(data.get("entries") or []), "drifted": drifted, "skipped": skipped}


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Studio mesh vs the game's baked quads")
    parser.add_argument("--golden", type=Path, default=None)
    parser.add_argument("--only", default="", help="comma separated block ids")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--json", type=Path, default=None, help="write the report here")
    parser.add_argument("--write-reference", type=Path, default=None,
                        help="freeze the golden into a small fingerprint file")
    parser.add_argument("--reference", type=Path, default=None,
                        help="verify the studio against a fingerprint file (no game needed)")
    parser.add_argument("--fail", action="store_true", help="exit 1 when anything drifts")
    parser.add_argument("--from-studio", action="store_true",
                        help="freeze the studio side instead of the golden (guards regressions in CI)")
    args = parser.parse_args(argv)
    if args.write_reference and args.from_studio:
        entries = []
        for block in sorted((load_golden(args.golden or project_paths.ROOT / "build/index/quads_runtime.json")
                             .get("blocks") or {})):
            for variant in (load_golden(args.golden or project_paths.ROOT / "build/index/quads_runtime.json")
                            .get("blocks") or {}).get(block, {}).get("variants") or []:
                state = variant["state"]
                if not block_mesh.state_covered(block, state):
                    continue
                quads = [quad for quad in studio_quads(block, state) if not quad.get("mirror")]
                entries.append({"block": block, "state": state, "count": len(quads),
                                "sha1": canonical(quads)})
        args.write_reference.parent.mkdir(parents=True, exist_ok=True)
        args.write_reference.write_text(json.dumps(
            {"namespace": project_paths.mod_id(), "entries": entries}, ensure_ascii=False, indent=1),
            encoding="utf-8")
        print(f"reference: {len(entries)} entries -> {args.write_reference}")
        return 0
    if args.reference:
        report = compare_reference(args.reference)
        print(f"reference entries {report['checked']} · drifted {len(report['drifted'])} · "
              f"uncovered {len(report['skipped'])}")
        for drift in report["drifted"][:20]:
            print(f"  {drift['block']} {drift['state']}: want {drift['wantCount']} quads "
                  f"({drift['want'][:10]}) got {drift['gotCount']} ({drift['got'][:10]})")
        return 1 if (report["drifted"] and args.fail) else 0
    golden_path = args.golden
    if golden_path is None or not Path(golden_path).is_file():
        fallback = project_paths.ROOT / "build/index/quads_runtime.json"
        if not fallback.is_file():
            print("no golden: run the client quad dump (gradlew runClient -Dquaddump=build/index/quads_runtime.json)")
            return 1
        golden_path = fallback
    golden = load_golden(golden_path)
    only = [name.strip() for name in args.only.split(",") if name.strip()] or None
    if args.write_reference:
        summary = write_reference(golden, args.write_reference, only)
        print(f"reference: {summary['entries']} entries -> {summary['path']}")
        return 0
    report = run(golden, only=only, verbose=args.verbose)
    print(f"blocks {report['blocks']} · geometries {report['checked']} · "
          f"matching {report['checked'] - len(report['problems'])} · differing {len(report['problems'])}"
          f" · uncovered {len(report.get('uncovered') or [])}")
    for problem in report["problems"][:20]:
        print(f"  {problem['block']} {problem['state']}: missing {problem['missing']} "
              f"texel {problem['texel']} extra {problem['extra']}")
    for entry in (report.get("uncovered") or [])[:5]:
        print(f"  uncovered {entry['block']} {entry['state']} (blockstate 没这一条)")
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if (report["problems"] and args.fail) else 0


if __name__ == "__main__":
    raise SystemExit(main())
