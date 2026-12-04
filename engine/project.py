"""Paths and identity the engine may rely on, resolved instead of hardcoded.

An engine command must work for any mod project. Anything that needs to know *which* project it is
running in asks this module: mod_id comes from gradle.properties (or MC_MOD_ID), and the resource
roots are derived from it. When detection fails the answer is a message naming what to set, not a
silent guess of some other project's id.
"""
from __future__ import annotations

import sys
from pathlib import Path

def _project_root() -> Path:
    """The checkout this toolkit is running inside, in either layout.

    A mod checkout keeps the toolkit at <mod>/tools/, the toolkit's own repository keeps deploy/ at
    the root. parents[2] is only correct for the first, and a wrong root sends the data lookups into
    a sibling directory that happens to exist.
    """
    here = Path(__file__).resolve()
    for candidate in here.parents:
        if (candidate / "tools" / "deploy").is_dir() or (
                (candidate / "deploy").is_dir() and (candidate / "mcmodel").is_dir()):
            return candidate
    return here.parents[2]


ROOT = _project_root()
# Inside the toolkit's own directory there is no project yet: the parent that has src/main is it.
if not (ROOT / "src" / "main").is_dir() and (ROOT.parent / "src" / "main").is_dir():
    ROOT = ROOT.parent
COMMON = Path(__file__).resolve().parents[1] / "common"
if str(COMMON) not in sys.path:
    sys.path.insert(0, str(COMMON))

from engine.config import get_artwork_dir, get_mod_id  # noqa: E402  (path bootstrap must run first)


def mod_id(override: str | None = None) -> str:
    detected = override or get_mod_id()
    if not detected:
        raise SystemExit(
            "cannot resolve mod_id: run from the mod project root (gradle.properties), "
            "or pass --mod-id / set MC_MOD_ID"
        )
    return detected


def assets_root(override: str | None = None) -> Path:
    return ROOT / "src" / "main" / "resources" / "assets" / mod_id(override)


def block_models(override: str | None = None) -> Path:
    return assets_root(override) / "models" / "block"


def block_textures(override: str | None = None) -> Path:
    return assets_root(override) / "textures" / "block"


def artwork_root(override: str | None = None, root: Path | None = None) -> Path:
    """Where this project keeps its authoring sources and human decisions.

    The toolkit reads them but never owns them: an engine command must still work for a project
    that names the directory something else (gradle.properties artwork_dir, or MC_ARTWORK_DIR).
    root is the project root when a command resolved one from its own arguments.
    """
    base = Path(root) if root is not None else ROOT
    return base / get_artwork_dir(override)


def java_source(kind: str, root: Path | None = None) -> Path | None:
    """The Java file that declares one registry, found by shape rather than by name.

    kind is items, blocks or tabs. A project may pin the filenames in
    artwork/index/java_sources.json; otherwise the file is found by what it contains, so the
    toolkit never has to know what a project calls its registry classes.
    """
    import json
    import re

    base = Path(root) if root is not None else ROOT
    pinned = artwork_root(root=base) / "index" / "java_sources.json"
    if pinned.is_file():
        try:
            name = json.loads(pinned.read_text(encoding="utf-8")).get(kind)
        except (OSError, ValueError):
            name = None
        if name:
            path = base / "src" / "main" / "java" / name
            if path.is_file():
                return path
    pattern = {
        "items": r"DeferredRegister\.Items|DeferredItem<",
        "blocks": r"DeferredRegister\.Blocks|DeferredBlock<",
        "tabs": r"output\.accept\(",
    }.get(kind)
    if pattern is None:
        return None
    start = base / "src" / "main" / "java"
    best: tuple[int, Path] | None = None
    if start.is_dir():
        for path in start.rglob("*.java"):
            try:
                hits = len(re.findall(pattern, path.read_text(encoding="utf-8", errors="replace")))
            except OSError:
                continue
            if hits and (best is None or hits > best[0]):
                best = (hits, path)
    return best[1] if best else None

def model_sources(override: str | None = None, root: Path | None = None) -> Path:
    return artwork_root(override, root) / "model_sources"


def collision_profiles(override: str | None = None, root: Path | None = None) -> Path:
    return artwork_root(override, root) / "collision_profiles"


def overrides_root(override: str | None = None, root: Path | None = None) -> Path:
    return artwork_root(override, root) / "overrides"


def collision_overrides(override: str | None = None, root: Path | None = None) -> Path:
    return overrides_root(override, root) / "collision_overrides.json"


def icon_overrides(override: str | None = None, root: Path | None = None) -> Path:
    return overrides_root(override, root) / "item_icon_overrides.json"


def recolor_root(override: str | None = None, root: Path | None = None) -> Path:
    """Reference ramps and per-piece registries: project art decisions, not engine constants."""
    return artwork_root(override, root) / "index" / "recolor"


def palettes(override: str | None = None, root: Path | None = None) -> Path:
    return recolor_root(override, root) / "palettes.json"


def palette_shading(override: str | None = None, root: Path | None = None) -> Path:
    return recolor_root(override, root) / "palette_shading.json"


def recolor_overrides(override: str | None = None, root: Path | None = None) -> Path:
    return recolor_root(override, root) / "recolor_overrides.json"


def resolve_texture(root: Path, texture_id: str) -> Path | None:
    """The PNG a texture reference names, in the project first and vanilla's unpacked tree second.

    Vanilla textures are NOT copied into src/main/resources; NeoGradle unpacks them into
    build/neoForm/<step>/steps/transformSource/transformed/assets. Without the fallback a sprite
    referencing e.g. minecraft:block/water_still renders as a flat grey block in offline previews.
    """
    namespace, separator, relative = texture_id.partition(":")
    if not separator:
        namespace, relative = "minecraft", texture_id
    if "/" not in relative:
        return None
    texture_type, name = relative.split("/", 1)
    direct = root / "src/main/resources/assets" / namespace / "textures" / texture_type / f"{name}.png"
    if direct.is_file():
        return direct
    if namespace == "minecraft":
        transformed_root = root / "build" / "neoForm"
        if transformed_root.is_dir():
            for step in sorted(transformed_root.iterdir()):
                candidate = (step / "steps" / "transformSource" / "transformed"
                             / "assets" / "minecraft" / "textures"
                             / texture_type / f"{name}.png")
                if candidate.is_file():
                    return candidate
    return None
