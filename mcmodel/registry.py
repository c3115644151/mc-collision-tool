"""The command table: what this toolkit can do, grouped by where it sits in the pipeline.

Every entry names a script that already exists; nothing here re-implements one. The point of the
table is that a person (or an agent) can ask "what can this do" without reading 100 filenames and
guessing which prefix means what. Stage names follow the pipeline, not the author's habits:

    source   read the artist's file and establish the facts a build may rely on
    build    turn those facts into blockstates, models, textures, icons, loot and lang
    gate     assert an invariant; a broken build must fail here, not in a screenshot
    observe  look at the running game, and make that look trustworthy

Anything not listed is legacy: it stays on disk because it documents a dead end, and no gate or
build task runs it.
"""
from __future__ import annotations

from pathlib import Path

from dataclasses import dataclass, field

@dataclass(frozen=True)
class Command:
    name: str
    stage: str
    script: str
    summary: str
    ci: bool = False
    needs_game: bool = False
    # Shown by `list` as the shape of the arguments a person has to supply.
    args: tuple[str, ...] = ()
    # Supplied automatically when nobody typed any: a multipart preview script takes different
    # flags per model, and a gate that depends on one must run it the same way every time.
    default_args: tuple[str, ...] = ()
    # False for commands that cannot run without a path or an id, so a batch build skips them
    # instead of failing on a missing argument.
    batch: bool = True
    # Commands that must run first because this one reads their output from build/. Gradle supplies
    # that order through task dependencies; outside Gradle it has to be declared here or the gate
    # fails on a missing intermediate file instead of on the thing it checks.
    requires: tuple[str, ...] = ()
    # Always placed before whatever the person typed. A multi-verb script (model.py) needs its verb
    # first, and prepending it here keeps the command table a table of capabilities rather than a
    # list of shims.
    verb: tuple[str, ...] = ()
    notes: str = ""

COMMANDS_ENGINE: tuple[Command, ...] = (
    Command("uv-audit", "source", "audit_model_uv_sources.py",
            "Check every source declares a resolution its uv scaling can be derived from.", ci=True),
    Command("vanilla-palettes", "source", "vanilla_palettes.py",
            "Sample the pinned client jar's wood/dye ramps into the recolor palette table.",
            args=("--jar <path>", "--out <path>"), batch=False),
    Command("contract", "observe", "print_contract.py",
            "Print the implementation contract: what a model must satisfy before it ships.",
            args=("[--section heading]",)),
    Command("source-info", "source", "source_info.py",
            "What a .bbmodel contains: elements, per-face uv windows, sheet sizes and opaque share.",
            args=("--source <bbmodel>",),
            notes="Structural companion to source-view. The viewport is the visual authority; this "
                  "answers how many elements, which uv window each face samples and how much of "
                  "the sheet is opaque, without opening Blockbench."),
    Command("collision-solve-all", "build", "solve_all_collisions.py",
            "Solve every authored model's collision boxes into build/collision/ for the tuner.",
            args=("[--mode fast|exact]", "[--only a,b]"), batch=False,
            notes="Seconds per model now; the artifacts are what collision-tuner and "
                  "collision-apply read. Overrides are never written here."),
    Command("collision-apply", "build", "apply_collision.py",
            "Apply per-cell collision overrides to a solved artifact and print the shape code.",
            batch=False, args=("--artifact <boxes.json> --block-id <id> [--check]",),
            notes="Reads the artifact run.py --json wrote; the solver stays out of the edit loop."),
    Command("norm-light", "build", "normalize_block_model_lighting.py",
            "Remove double darkening where paint and ambient occlusion disagree."),
    Command("norm-particles", "build", "normalize_block_model_particles.py",
            "Point every model's particle texture at an existing file."),
    Command("norm-icons", "build", "normalize_item_icons.py",
            "Rewrite item definitions so every block item resolves to a real icon.",
            default_args=("--apply",)),
    Command("jar", "build", "gradle:jar",
            "Compile the mod jar so a gate can inspect what actually ships.", batch=False,
            notes="No arguments: it packages whatever src/ currently holds."),
    Command("import-bbmodel", "build", "import_java_block_bbmodel.py",
            "Convert a java_block .bbmodel into a block model on the 0..16 uv grid.", batch=False,
            args=("<source.bbmodel> --model-out <json> --texture-out <png> [--mod-id <id>]",),
            notes="The source is positional; multi-texture sources also take --texture-dir and "
                  "--texture-prefix."),
    Command("install", "build", "install_piece.py",
            "Run the engine half of installing one model from a small spec.", batch=False,
            args=("<spec.json> [--dry-run]",),
            notes="Orchestrates existing commands in pipeline order; it writes no content itself, "
                  "so any step can be rerun with `mcmodel run <name>`."),
    Command("import-cube", "build", "import_simple_cube_block.py",
            "Convert a single full-cube .bbmodel into plain block + item assets.", batch=False,
            args=("<source.bbmodel> <block_id>",)),
    Command("split-parts", "build", "split_model_parts.py",
            "Split a model into parts a multipart blockstate can show or hide.", batch=False,
            args=("<model.json> --part <name>=<indices> [--translate <name>=<x,y,z>]",)),
    Command("seated", "build", "create_seated_model.py",
            "Produce a seated variant (flower pot on a stand) from a base model.", batch=False,
            args=("<source.json> <output.json> [--shift <model-px>] [--verify]",)),
    Command("bake-rotation", "build", "bake_rotated_cubes.py",
            "Bake element rotations into explicit geometry where the loader cannot honour them.",
            batch=False, args=("<source.json> --out <json> [--step <degrees>]",)),
    Command("gate-registry", "gate", "test_command_registry.py",
            "The command table still matches the disk, and every gate declares what it needs.",
            ci=True, notes="Reads registry.py and the deploy directory; needs no generated file."),
    Command("shape-check", "observe", "shape_check.py",
            "List states whose game shape reaches outside the block's own drawn geometry.",
            args=("[--shapes FILE] [--out FILE] [--tolerance PX]",), batch=False,
            notes="Report only: the per-state dump is the game's own answer; multi-cell pieces are skipped."),
    Command("model-spec", "build", "model_spec.py",
            "Check an assets tree against the model contract and attribute every deviation.",
            args=("[--assets DIR] [--artifacts DIR] [--out FILE]",), batch=False,
            notes="Writes build/spec_report.json; exit 1 only on data-defect or the tool's own bugs."),
    Command("gate-engine-purity", "gate", "test_engine_purity.py",
            "The toolkit source never names one project's content: ids, models, parts.",
            ci=True,
            notes="Matches the project's artwork/index/engine_purity_terms.json when present; "
                  "without it the gate still checks the toolkit root."),
    Command("gate-shape-check", "gate", "test_shape_check.py",
            "The shape/model comparison only reports shapes reaching outside the model.",
            ci=True, notes="Pure function tests; reads no dump."),
    Command("gate-model-spec", "gate", "test_model_spec.py",
            "The spec gate fails on contradictions and our own bugs, not on other people's choices.",
            ci=True, notes="Builds throwaway assets trees; reads no generated artefact."),
    Command("label-coverage", "observe", "label_coverage.py",
            "Which multi-variant blocks still read as pose=wall_stack instead of words."),
    Command("gate-variant-labels", "gate", "test_variant_labels.py",
            "The variant labeller is an interpreter: made-up projects, no wording of ours.",
            ci=True,
            notes="Writes temporary spec files; it reads no generated artefact."),
    Command("gate-engine-entry-smoke", "gate", "test_engine_entry_smoke.py",
            "Every engine package answers one cheap entry call without a project.",
            ci=True,
            notes="Guards the name a mechanical move leaves behind inside a function body: a "
                  "missing import is a NameError only at call time, so imports and compileall "
                  "both stay green."),
    Command("gate-portable", "gate", "test_portable_core.py",
            "Fail if anything the engine imports mentions this project's id.",
            ci=True,
            notes="Reads source only: it walks the import graph from the engine commands, "
                  "so it needs no built artefact first."),
    Command("gate-collision-overrides", "gate", "test_collision_overrides.py",
            "A collision override replaces its cell wholesale, and a bad box fails here.",
            ci=True,
            notes="Unit tests over in-memory artifacts; nothing on disk to wait for."),
    Command("gate-gradle-launcher", "gate", "test_gradle_launcher.py",
            "Gradle still runs when the wrapper's lock file is stuck: use the unpacked dist.",
            ci=True,
            notes="Pure path logic against temp dirs; no Gradle, no build."),
    Command("gate-collision-air", "gate", "test_collision_air.py",
            "The vectorised air count equals the per-voxel definition, voxel for voxel.",
            ci=True,
            notes="Random grids, fractional boxes and boxes leaving the grid; no artefacts needed."),
    Command("gate-collision-compress", "gate", "test_collision_compress.py",
            "The vectorised greedy merge yields the same boxes as the walk it replaced.",
            ci=True,
            notes="Random occupancy grids compared box by box; the merge order is the contract."),
    Command("block-index", "build", "block_index.py",
            "One index of the block list the studio serves: names, icons, cells, game shapes, variants.",
            notes="Writes build/index/blocks.json; needs the game shape dump for the shipped numbers."),
    Command("game-shapes", "build", "game_shapes.py",
            "What the game itself collides with for each block, read from the runtime dump plus Java.",
            notes="Writes build/index/shapes.json; a dump without variants still works, states just fall back."),
    Command("collision-audit", "observe", "collision_audit.py",
            "Every collision box against the model it belongs to, block by block and cell by cell.",
            notes="Writes a JSON report; informational kinds (invisible cells, missing artifacts) "
                  "are separated from real defects."),
    Command("gate-collision-hugs-model", "gate", "test_collision_hugs_model.py",
            "No collision box floats away from its model, for every block the studio shows.",
            ci=True,
            notes="Runs deploy/collision_audit.py and fails on detached boxes, model-less cells or "
                  "errors; a multiblock's collision-only cells and missing artifacts stay informational."),
    Command("architecture-audit", "gate", "architecture_audit.py",
            "The toolkit structure against ARCHITECTURE.md, within the budget that file names.",
            ci=True, default_args=("--fail",), batch=False,
            notes="The three remaining sys.path bootstraps are the documented ones; a fourth fails here."),
    Command("shape-coverage", "observe", "shape_coverage.py",
            "How many of the studio's states the game itself answered for.",
            notes="Reads build/index/shapes.json; the holes it lists are the blocks whose state "
                  "the dump could not resolve (a shape that needs neighbours, a state the block "
                  "class rejects). Not a gate: an unanswered state is a fact to report."),
    Command("collision-diff", "observe", "collision_diff.py",
            "Every block whose tuned boxes the game does not collide with, with the Java line to edit.",
            args=("[--json PATH]", "[--fail]", "[--only BLOCK]"), batch=False,
            notes="Read-only report; --fail makes it a gate. Built on apply_collision.diff_game, "
                  "so an unreadable dynamic shape stays unknown instead of unsynced."),
    Command("gate-collision-diff", "gate", "test_collision_diff.py",
            "The batch report calls a cell unsynced only when the game has a reading to compare.",
            ci=True,
            notes="Mocked shapes: no dump needed, and the false-alarm case stays pinned."),
    Command("uv-probe", "observe", "uv_probe.py",
            "Which texture pixels each face of a model samples, and how much of it is near-white.",
            notes="Answers whether a white face is the renderer or the asset; --json for machines."),
    Command("quad-parity", "observe", "quad_parity.py",
            "Compare the studio's mesh against the quads Minecraft baked, state by state.",
            args=("[--only a,b]", "[--verbose]"), batch=False,
            notes="Golden: build/index/quads_runtime.json from QuadDumpClient "
                  "(gradlew runClient -Dquaddump=...). Positions in block pixels, uv in "
                  "texels of each quad's own sprite, so the two atlases never matter."),
    Command("gate-render-parity", "gate", "test_render_parity.py",
            "Every block state still draws the quads that were verified against the game.",
            ci=True,
            notes="Frozen fingerprint (<project>/artwork/index/quads_parity_reference.json) taken at 695/695 live parity; "
                  "re-freezing needs a client dump, so drift is a decision, not an automatic update."),
    Command("gate-quad-parity", "gate", "test_quad_parity.py",
            "The parity comparator can tell a real match from a flipped or moved quad.",
            ci=True,
            notes="Synthetic quads: no game dump needed, and a false pass would hide a broken viewport."),
    Command("gate-page-integrity", "gate", "test_page_integrity.py",
            "The studio page is still one whole page: closed, scripted, with its boot path.",
            ci=True,
            notes="A truncated page still serves and parses as HTML; the gate counts what a byte count catches."),
    Command("gate-install-plan", "gate", "test_install_plan.py",
            "The install facade keeps pipeline order, and a bad spec fails at the door.",
            ci=True,
            notes="Reads no artefacts: it calls the plan function directly and checks the order."),
    Command("gate-imports", "gate", "test_python_imports.py",
            "Every tool script's imports resolve, including the ones that arrive through sys.path.",
            ci=True, notes="Reads the .py files themselves, so it needs nothing built."),
    Command("gate-render-semantics", "gate", "test_render_semantics_gate.py",
            "Opaque shells, draw order and render_type: the three traps that hide a core.", ci=True,
            notes="Reads every model in src/, so it is only meaningful after the batch build."),
    Command("gate-light", "gate", "test_block_model_lighting.py",
            "Ambient occlusion overrides are intentional and local.", ci=True,
            notes="Reads every model in src/, so it is only meaningful after the batch build."),
    Command("gate-icon-proxies", "gate", "validate_item_icon_proxies.py",
            "Every GUI icon proxy resolves to the model its item definition names.", ci=True,
            requires=("norm-icons",)),
    Command("gate-cell-map", "gate", "test_collision_cell_map.py",
            "Multi-cell boxes map to layer/column/row and stay inside their own cell.", ci=True,
            notes="Pure arithmetic on synthetic cubes: no model, texture or game involved."),
    Command("gate-generated-clean", "gate", "test_generated_clean.py",
            "The committed generated tree is what the generators just produced.", ci=True,
            notes="Runs last: every producer must have written before this compares the tree to HEAD."),
    Command("gate-import", "gate", "test_import_java_block_bbmodel.py",
            "The importer's uv scaling and cell slicing stay correct.", ci=True,
            notes="Unit test of the importer: writes to a temporary directory and needs no generated file."),
    Command("build-game-icon-sheet", "observe", "build_game_icon_sheet.py",
            "Assemble in-game container screenshots into one labelled icon sheet.",
            args=("[--plan PLAN]", "[--out OUT]"), batch=False),
    Command("gui-shade-diagnose", "observe", "diag_gui_shading.py",
            "Fit Minecraft's effective GUI face shading from a real in-game capture.",
            args=("[--plan PLAN]", "[--report REPORT]"), batch=False),
    Command("vanilla-shade-probe", "observe", "probe_vanilla_shade.py",
            "Compare vanilla GUI item shading with the offline renderer.",
            args=("--plan PLAN", "[--report REPORT]"), batch=False),
    Command("find-icon", "observe", "find_icon.py",
            "Locate an icon in a screenshot, crop it and print a colour census.",
            args=("--image IMAGE", "--out OUT"), batch=False),
    Command("shot-audit", "observe", "shot_audit.py",
            "Judge a scene_probe screenshot on its own pixels, using the probe's recorded crop.",
            args=("build/probes/<name>.json",), batch=False),
    Command("preview-icons", "observe", "preview_item_icons.py",
            "Render GUI icons and their measured silhouettes."),
    Command("collision-tuner", "observe", "collision_tuner.py",
            "Solve in the background, then edit boxes on the projection and save the override.",
            args=("[--port N]",), batch=False,
            notes="Writes tools/deploy/collision_overrides.json; gate-collision-overrides reads it."),
    Command("icon-tuner", "observe", "icon_tuner.py",
            "Tune GUI icons against the game's own values, with the vanilla slot as the ruler.",
            args=("[--port N]",), batch=False,
            notes="Writes item_icon_overrides.json; norm-icons turns it into the shipped proxies."),
    Command("reload", "observe", "reload_client_f3t.ps1",
            "Ask the preview client to reload resources; screenshots need ~25 s after this.",
            needs_game=True),
)

STAGES = ("source", "build", "gate", "observe")
NORMALIZERS: frozenset[str] = frozenset({"norm-light", "norm-particles", "norm-icons"})

def _project_table_path() -> Path | None:
    """Where this project keeps its command table.

    The package location wins: a project that has grown a `pipeline/` package keeps its table there,
    next to the generators the table names. The flat `scripts/pipeline/commands.py` stays readable
    during the move, so a checkout that has not switched yet keeps working.
    """
    root = Path(__file__).resolve().parents[2]
    for relative in ("pipeline/registry.py", "scripts/pipeline/commands.py"):
        candidate = root / relative
        if candidate.is_file():
            return candidate
    return None


def _load_project_table():
    """<project>/pipeline/registry.py (or the older scripts/pipeline/commands.py).

    Which pieces a mod ships, their defaults and the gates that assert them are data about that
    mod, not a toolkit capability. A standalone toolkit checkout has no such file and still runs
    every command it does have; a project checkout gets its own table merged in.
    """
    import importlib.util
    import sys

    path = _project_table_path()
    if path is None:
        return None
    spec = importlib.util.spec_from_file_location("project_commands_table", path)
    if not spec or not spec.loader:
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules["project_commands_table"] = module
    spec.loader.exec_module(module)
    return module

_PROJECT_TABLE = _load_project_table()
_PROJECT_COMMANDS: tuple[Command, ...] = tuple(getattr(_PROJECT_TABLE, "COMMANDS", ()) or ())
COMMANDS: tuple[Command, ...] = COMMANDS_ENGINE + _PROJECT_COMMANDS
BY_NAME = {command.name: command for command in COMMANDS}
ICON_READERS: frozenset[str] = frozenset(getattr(_PROJECT_TABLE, "ICON_READERS", ()) or ())
MODEL_WRITERS: frozenset[str] = frozenset({"collision-solve-all"}) | frozenset(
    getattr(_PROJECT_TABLE, "MODEL_WRITERS", ()) or ())
_PROJECT_NAMES: frozenset[str] = frozenset(command.name for command in _PROJECT_COMMANDS)

def owner(command: Command) -> str:
    """'project' for a command the project table declares, 'engine' for one the toolkit ships."""
    return "project" if command.name in _PROJECT_NAMES else "engine"

def engine_commands() -> tuple[Command, ...]:
    return tuple(command for command in COMMANDS if owner(command) == "engine")

def project_commands() -> tuple[Command, ...]:
    return tuple(command for command in COMMANDS if owner(command) == "project")

def stage_commands(stage: str) -> tuple[Command, ...]:
    return tuple(command for command in COMMANDS if command.stage == stage)

def gate_commands() -> tuple[Command, ...]:
    return tuple(command for command in COMMANDS if command.stage == "gate" and command.ci)
