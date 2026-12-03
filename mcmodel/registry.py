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


COMMANDS: tuple[Command, ...] = (
    # ---------------------------------------------------------------- source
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
    Command("source-view", "source", "model.py",
            "Capture Blockbench's own viewport of a source: the only reference image that counts.",
            verb=("viewport",), args=("--source <bbmodel>", "[--reuse]"), batch=False),
    Command("export-source", "source", "model.py",
            "Blockbench's own java_block export, optionally diffed against the shipped model.",
            verb=("export",), args=("--source <bbmodel>", "[--model <name>]"), batch=False),

    # ----------------------------------------------------------------- build
    # Order matters twice over. Every generator owns its source asset and rewrites src models, so
    # the normalisers have to run after the whole generator set; and prepare-wardrobe-gui draws GUI
    # art from models that are already normalised, which is why it sits past light and particles
    # rather than among the generators. This mirrors the processResources chain in build.gradle.
    Command("prepare-brewing", "build", "prepare_brewing_assets.py",
            "Rebuild brewing barrel and bottle assets."),
    Command("prepare-brewing-gui", "build", "prepare_brewing_gui_art.py",
            "Rebuild brewing GUI art."),
    Command("prepare-entryway", "build", "prepare_entryway_models.py",
            "Rebuild the entryway set: boards, racks, parasol, rug."),
    Command("prepare-paintings", "build", "prepare_wall_painting_variants.py",
            "Rebuild wall painting variants."),
    Command("prepare-planter", "build", "prepare_spruce_planter.py",
            "Rebuild the spruce planter's three layers."),
    Command("prepare-piano", "build", "prepare_piano_models.py",
            "Rebuild the piano's six cell models, key field and palette sheet."),
    Command("prepare-party-lights", "build", "prepare_party_lights_models.py",
            "Rebuild the party light: one shell and one core from the artist's animated sheet."),
    Command("prepare-currency", "build", "prepare_currency_models.py",
            "Rebuild coin piles and their stack states."),
    Command("prepare-rope", "build", "prepare_hanging_rope_models.py",
            "Rebuild hanging rope segments."),
    Command("prepare-basket", "build", "prepare_glow_berry_basket_models.py",
            "Rebuild glow berry basket variants."),
    Command("prepare-wardrobe", "build", "prepare_wardrobe_models.py",
            "Rebuild wardrobe halves and doors."),
    Command("recolor", "build", "recolor_pieces.py",
            "Rebuild every wood variant of a recolourable piece from the artist's delivery and the "
            "pinned palette.", batch=False, args=("<piano|table> <bbmodel> [--woods <list>]",)),
    Command("prepare-instruments", "build", "prepare_instrument_models.py",
            "Rebuild the scroll model and the gramophone's OBJ export."),
    Command("collision-solve-all", "build", "solve_all_collisions.py",
            "Solve every authored model's collision boxes into build/collision/ for the tuner.",
            args=("[--mode fast|exact]", "[--only a,b]"), batch=False,
            notes="Seconds per model now; the artifacts are what collision-tuner and "
                  "collision-apply read. Overrides are never written here."),
    Command("collision-apply", "build", "apply_collision.py",
            "Apply per-cell collision overrides to a solved artifact and print the shape code.",
            batch=False, args=("--artifact <boxes.json> --block-id <id> [--check]",),
            notes="Reads the artifact run.py --json wrote; the solver stays out of the edit loop."),
    # Normalisers rewrite what the generators just wrote, so they have to run last: a fresh model
    # keeps its packed atlas (or its unfitted icon) until the next build if a normaliser ran first.
    Command("norm-light", "build", "normalize_block_model_lighting.py",
            "Remove double darkening where paint and ambient occlusion disagree."),
    Command("norm-particles", "build", "normalize_block_model_particles.py",
            "Point every model's particle texture at an existing file."),
    Command("prepare-wardrobe-gui", "build", "prepare_wardrobe_gui.py",
            "Rebuild the wardrobe GUI art."),
    # normalize_item_icons.py only audits unless it is told --apply, and an audit step that silently
    # writes nothing is worse than no step: the gates then read item definitions no build ever
    # touched. The flag is part of the command, not something to remember.
    Command("norm-icons", "build", "normalize_item_icons.py",
            "Rewrite item definitions so every block item resolves to a real icon.",
            default_args=("--apply",)),

    # Icon previews read generated models, so they sit after the normalisers. Each one writes the
    # silhouette report its gate compares against, which is why the gates name them as requires.
    Command("preview-currency-icons", "build", "preview_currency_item_icons.py",
            "Draw coin pile icons and the silhouette report the currency gate reads."),
    Command("preview-wardrobe-icon", "build", "preview_item_icons.py",
            "Draw the wardrobe item icon and its silhouette report.",
            default_args=("--items", "wardrobe", "--vanilla-reference",
                          "--output", "build/requested_models/wardrobe_item_preview.png",
                          "--report", "build/requested_models/wardrobe_item_preview.json")),
    Command("preview-basket-icon", "build", "preview_item_icons.py",
            "Draw the glow berry basket icon and its silhouette report.",
            default_args=("--items", "glow_berry_basket",
                          "--output", "build/glow_berry_basket_models/item_icon_preview.png",
                          "--report", "build/glow_berry_basket_models/item_icon_preview.json")),

    # One-shot tools: each needs a path or an id, so they run on demand and a batch build skips
    # them. They stay listed because "which tool turns which format" is the question this table
    # exists to answer.
    #
    # Only real entry points are listed. split_model_cells.py, block_item_model.py,
    # item_icon_preview.py and item_icon_proxy.py are modules the generators and the gates import;
    # they have no main(), so listing them as commands sent people to run a file that does nothing
    # on its own. export_free_obj.py has a main() but it hard-codes the record player source, which
    # is why prepare-instruments owns it instead.
    # The packaging step is the one command here that runs Gradle rather than a script, because the
    # artefact under test is the jar itself.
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

    # ------------------------------------------------------------------ gate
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
    Command("gate-shape-check", "gate", "test_shape_check.py",
            "The shape/model comparison only reports shapes reaching outside the model.",
            ci=True, notes="Pure function tests; reads no dump."),
    Command("gate-model-spec", "gate", "test_model_spec.py",
            "The spec gate fails on contradictions and our own bugs, not on other people's choices.",
            ci=True, notes="Builds throwaway assets trees; reads no generated artefact."),
    Command("label-coverage", "observe", "label_coverage.py",
            "Which multi-variant blocks still read as pose=wall_stack instead of words."),
    Command("gate-label-coverage", "gate", "test_label_coverage.py",
            "The coverage account is real: rules produce words, and the gaps are listed.",
            ci=True,
            requires=("block-index",)),
    Command("gate-variant-labels", "gate", "test_variant_labels.py",
            "The variant labeller is an interpreter: made-up projects, no wording of ours.",
            ci=True,
            notes="Writes temporary spec files; it reads no generated artefact."),
    Command("gate-variant-labels-data", "gate", "test_variant_labels_data.py",
            "This project's variant wording is the data file's: stacks, shared blocks, no repeats.",
            ci=True,
            notes="Reads artwork/index/variant_labels.json plus the blockstates it names."),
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
    Command("gate-collision-tuner", "gate", "test_collision_tuner.py",
            "The tuner writes only sane boxes, and a reset leaves no empty entry behind.",
            ci=True,
            notes="Pure functions against a temporary artifact: the browser half is "
                  "deploy/test_collision_tuner_ui.mjs, which needs Edge and stays out of CI."),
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
    Command("gate-block-mesh", "gate", "test_block_mesh.py",
            "The viewport mesh matches FaceInfo, Quadrant, CuboidRotation and animation frames.",
            ci=True,
            notes="Pins corner order, uv quadrant shift, right-handed element rotation, rescale, frame-zero cropping."),
    Command("shape-coverage", "observe", "shape_coverage.py",
            "How many of the studio's states the game itself answered for.",
            notes="Reads build/index/shapes.json; the holes it lists are the blocks whose state "
                  "the dump could not resolve (a shape that needs neighbours, a state the block "
                  "class rejects). Not a gate: an unanswered state is a fact to report."),
    Command("gate-game-shapes", "gate", "test_game_shapes.py",
            "The Java shape reader keeps reading Java: D suffixes, LAYER switches, bounds.",
            ci=True,
            notes="Pure parsing against an inline class plus the real coat rack; no build needed."),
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
                  "(gradlew runClient -Ddwellingcraft.quaddump=...). Positions in block pixels, uv in "
                  "texels of each quad's own sprite, so the two atlases never matter."),
    Command("gate-render-parity", "gate", "test_render_parity.py",
            "Every block state still draws the quads that were verified against the game.",
            ci=True,
            notes="Frozen fingerprint (deploy/fixtures/quads_reference.json) taken at 695/695 live parity; "
                  "re-freezing needs a client dump, so drift is a decision, not an automatic update."),
    Command("gate-quad-parity", "gate", "test_quad_parity.py",
            "The parity comparator can tell a real match from a flipped or moved quad.",
            ci=True,
            notes="Synthetic quads: no game dump needed, and a false pass would hide a broken viewport."),
    Command("gate-uv-probe", "gate", "test_uv_probe.py",
            "The uv probe keeps pointing at the pixels a face really samples.",
            ci=True,
            notes="Pins the wishing well roof-top uv: pale in the .bbmodel too, so asset not renderer."),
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
    Command("gate-assets", "gate", "test_requested_model_assets.py",
            "Requested models have blockstates, item models, loot, tags and lang.", ci=True,
            requires=("norm-icons",)),
    Command("gate-bounds", "gate", "test_model_bounds.py",
            "Element bounds stay inside the range the block model format accepts.", ci=True,
            notes="Reads every model in src/, so it is only meaningful after the batch build."),
    Command("gate-slices", "gate", "test_sliced_render_shapes.py",
            "Every sliced blockstate owner renders its model instead of an empty shape.", ci=True,
            notes="Reads every blockstate and its owner class in src/, so it follows the batch build."),
    Command("gate-render-semantics", "gate", "test_render_semantics_gate.py",
            "Opaque shells, draw order and render_type: the three traps that hide a core.", ci=True,
            notes="Reads every model in src/, so it is only meaningful after the batch build."),
    Command("gate-light", "gate", "test_block_model_lighting.py",
            "Ambient occlusion overrides are intentional and local.", ci=True,
            notes="Reads every model in src/, so it is only meaningful after the batch build."),
    Command("gate-particles", "gate", "test_block_model_particles.py",
            "Particle textures resolve.", ci=True, requires=("norm-particles",)),
    Command("gate-lang", "gate", "test_localization_catalog.py",
            "Every registered content name has en_us and zh_cn entries.", ci=True,
            notes="Reads the datagen output in src/generated; rerun gradlew runClientData after adding a name."),
    Command("gate-tab", "gate", "test_creative_tab_coverage.py",
            "Every item lands in a creative tab.", ci=True, requires=("prepare-currency",)),
    Command("gate-party-lights", "gate", "party_lights_report.py",
            "The light still matches its source sheet: geometry, uv, alpha, draw order, states.", ci=True,
            requires=("prepare-party-lights",)),
    Command("gate-recolor", "gate", "test_recolor_variants.py",
            "Shipped colour variants are the artist's atlas with only the mask repainted: chroma from "
            "the pinned palette, luminance untouched, geometry and blockstate wired for every wood.",
            ci=True,
            notes="Reads src/ and deploy/palettes.json, so it follows the recolor build; it does not run "
                  "it because the build needs a bbmodel path."),
    Command("gate-piano-keys", "gate", "piano_key_report.py",
            "The keyboard's key widths, gaps, black-key ratio and texture seams.", ci=True,
            requires=("prepare-piano",)),
    Command("gate-instruments", "gate", "test_instrument_models.py",
            "Instrument cell fragments, textures and collision tables.", ci=True,
            requires=("prepare-instruments", "prepare-piano", "norm-icons")),
    Command("gate-entryway", "gate", "test_entryway_models.py",
            "Entryway furniture: geometry, variants, collision, icons.", ci=True,
            requires=("prepare-entryway", "norm-particles", "norm-icons")),
    Command("gate-currency", "gate", "test_currency_assets.py",
            "Coin piles: stack data, blockstates, item models.", ci=True,
            requires=("prepare-currency", "preview-currency-icons", "norm-icons")),
    Command("gate-wardrobe", "gate", "test_wardrobe_assets.py",
            "Wardrobe halves, doors and GUI art.", ci=True,
            requires=("prepare-wardrobe", "prepare-wardrobe-gui", "preview-wardrobe-icon", "norm-icons")),
    Command("gate-rope", "gate", "test_hanging_rope_assets.py",
            "Rope segments connect and terminate correctly.", ci=True,
            requires=("prepare-rope",)),
    Command("gate-basket", "gate", "test_glow_berry_basket_assets.py",
            "Glow berry basket variants and occupancy.", ci=True,
            requires=("prepare-basket", "preview-basket-icon", "norm-icons")),
    Command("gate-outdoor", "gate", "test_recent_outdoor_assets.py",
            "Outdoor set geometry and assets.", ci=True,
            requires=("prepare-planter", "prepare-paintings", "norm-icons")),
    Command("gate-jar", "gate", "test_jar_contents.py",
            "The jar packages the resources, fonts and classes the features need at runtime.", ci=True,
            requires=("jar",)),
    Command("gate-icon-proxies", "gate", "validate_item_icon_proxies.py",
            "Every GUI icon proxy resolves to the model its item definition names.", ci=True,
            requires=("norm-icons",)),
    Command("gate-collision", "gate", "audit_recent_outdoor_collisions.py",
            "Declared collision shapes still cover the models they belong to.", ci=True,
            notes="Reads every model in src/, so it is only meaningful after the batch build."),
    Command("gate-references", "gate", "test_model_references.py",
            "Every model, texture and parent a resource file names exists on disk.", ci=True,
            notes="Reads only committed resource files, so it needs no build; it is the one gate that "
                  "looks at references in the direction the per-feature gates never check."),
    Command("gate-cell-map", "gate", "test_collision_cell_map.py",
            "Multi-cell boxes map to layer/column/row and stay inside their own cell.", ci=True,
            notes="Pure arithmetic on synthetic cubes: no model, texture or game involved."),
    Command("gate-generated-clean", "gate", "test_generated_clean.py",
            "The committed generated tree is what the generators just produced.", ci=True,
            notes="Runs last: every producer must have written before this compares the tree to HEAD."),
    Command("gate-import", "gate", "test_import_java_block_bbmodel.py",
            "The importer's uv scaling and cell slicing stay correct.", ci=True,
            notes="Unit test of the importer: writes to a temporary directory and needs no generated file."),

    # --------------------------------------------------------------- observe
    Command("ship", "observe", "model.py",
            "One piece end to end: generate --mirror, source-difference gate, reload, shoot, census.",
            verb=("ship",), needs_game=True, args=("<piece>",), batch=False),
    Command("shot", "observe", "model.py",
            "The only safe way to sample the game: stage the scene, shoot, crop, colour census.",
            verb=("live",), needs_game=True, args=("--piece <name>", "[--job <json>]", "[--reload]"),
            batch=False),
    Command("sweep", "observe", "model.py",
            "One generator constant, several values, one camera, one labelled comparison sheet.",
            verb=("sweep",), needs_game=True, args=("--piece <name>", "--param <NAME>", "--values a,b,c"),
            batch=False),
    Command("compare", "observe", "model.py",
            "Source vs shipped: viewport/live side by side, or per-face uv and coordinate diff.",
            verb=("compare",), args=("--piece <name>", "[--viewport <png> --live <png>]"), batch=False),
    Command("preview-model", "observe", "model.py",
            "Offline render for geometry only: no mip, no back-face culling, not a visual verdict.",
            verb=("preview",), args=("<models>", "[--raw <bbmodel>]", "[--views front,quarter]"),
            batch=False),
    # ---- 逐个定性的历史脚本：能跑、能再生已发布资源的，收进表里；不能跑的已删。
    Command("build-book-stage-models", "build", "build_book_stage_models.py",
            "Build the 1..4 book-count stack models and the camp-book blockstate from the art source.",
            args=("<ground_model>", "<wall_model>", "<output_dir>", "<blockstate>"), batch=False),
    Command("build-seamless-table-models", "build", "build_seamless_table_models.py",
            "Build the seamless table multipart models from the artist's modified export.",
            args=("<model>", "<output_dir>"), batch=False),
    Command("build-bulletin-paper-assets", "build", "build_bulletin_paper_assets.py",
            "Build the notebook editor background; notice paper geometry comes from its BBModel."),
    Command("prepare-globe-render-parts", "build", "prepare_globe_render_parts.py",
            "Split the globe sphere from its fixed stand for block-entity rendering."),
    Command("prepare-mirror-models", "build", "prepare_mirror_models.py",
            "Import the cheval mirror: moving panel, static strut and the cells that hold them.",
            args=("--drop-elements I[,I...] --drop-reason TEXT",), batch=False,
            notes="Element 5 sits outside the 1x2x1 footprint; design/mirror.md §9 leaves drop/keep to the "
                  "author, so this runs only with a recorded reason."),
    Command("prepare-one-cell-canopy-parts", "build", "prepare_one_cell_canopy_parts.py",
            "Split canopy side sheets so adjacent canopies hide only their shared skins."),
    Command("prepare-shallow-bridge", "build", "prepare_shallow_bridge.py",
            "Stage the artist's grouped bridge deck source for runtime assembly."),
    Command("gen-party-lights-dial", "build", "gen_party_lights_dial.py",
            "Generate the party-lights dial wheel: base rings, sector highlights, brightness gauge."),
    Command("build-game-icon-sheet", "observe", "build_game_icon_sheet.py",
            "Assemble in-game container screenshots into one labelled icon sheet.",
            args=("[--plan PLAN]", "[--out OUT]"), batch=False),
    Command("compose-table-state", "observe", "compose_table_state.py",
            "Resolve a seamless-table laying into one block model, straight from the shipped blockstate.",
            args=("--out OUT", "[--rect RECT]"), batch=False),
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
    Command("preview-bulletin-notice-screen", "observe", "preview_bulletin_notice_screen.py",
            "Compose a local screen preview with the same TTF providers as the in-game editor."),
    Command("preview-bulletin-pages", "observe", "preview_bulletin_posted_pages.py",
            "Render a local 3D check of the board surface with dynamically placed sample sheets."),
    Command("preview-bulletin-page-variants", "observe", "preview_bulletin_page_variants.py",
            "Contact sheet of the recentered, original BBModel paper-plane variants."),
    Command("piano-art-brief", "source", "piano_art_brief.py",
            "Derive the piano keyboard's per-key geometry for the art brief from PianoBlock.java."),
    Command("preview-icons", "observe", "preview_item_icons.py",
            "Render GUI icons and their measured silhouettes."),
    Command("preview-collision", "observe", "preview_collision_profiles.py",
            "Draw each collision profile against its model."),
    Command("preview-multiblock-collision", "observe", "preview_multiblock_collision.py",
            "Render one preview per multiblock cell so a split hit box can be eyeballed.",
            args=("--model FILE", "--report FILE", "--output FILE"), batch=False,
            notes="prepare-entryway renders its own previews; this is the same tool for one board."),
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

BY_NAME = {command.name: command for command in COMMANDS}
STAGES = ("source", "build", "gate", "observe")
# Declared, not inferred from a name prefix. A full build runs generators, then these two phases in
# order: normalisers rewrite what the generators wrote, and the icon previews read the icons the
# normalisers just produced (their reports are asserted by the gates).
NORMALIZERS: frozenset[str] = frozenset({"norm-light", "norm-particles", "norm-icons"})
ICON_READERS: frozenset[str] = frozenset({"preview-basket-icon", "preview-wardrobe-icon",
                                          "preview-currency-icons"})
# Generators that write models/block/*.json. Run on its own, such a command must leave the tree the
# way a full batch would: it rewrites models from the artist's source, so the particle tile the last
# normalisation produced is gone until the normaliser runs again. A gate that follows then reads a
# bare atlas reference and reports it as a content bug. Declared as a set instead of one field per
# command because the rule is "writes models", not a per-command decision to remember.
MODEL_WRITERS: frozenset[str] = frozenset({
    "prepare-brewing", "prepare-entryway", "prepare-paintings", "prepare-planter", "prepare-piano",
    "prepare-party-lights", "prepare-currency", "prepare-rope", "prepare-basket", "prepare-wardrobe",
    "prepare-instruments", "prepare-wardrobe-gui", "prepare-globe-render-parts",
    "prepare-mirror-models", "prepare-one-cell-canopy-parts", "prepare-shallow-bridge",
    "gen-party-lights-dial", "build-book-stage-models", "build-seamless-table-models",
    "build-bulletin-paper-assets", "collision-solve-all",
})


def stage_commands(stage: str) -> tuple[Command, ...]:
    return tuple(command for command in COMMANDS if command.stage == stage)


def gate_commands() -> tuple[Command, ...]:
    return tuple(command for command in COMMANDS if command.stage == "gate" and command.ci)

# ---------------------------------------------------------------- ownership
# Two kinds of command live in one table, and the difference decides whether the table can be
# handed to another mod at all:
#
#   engine   takes a path, a model set or an id and does not know which pieces exist.  Every
#            pastoraled piece could vanish and this command would still be correct.
#   project  encodes dwelling-craft's content: its piece list, its item ids, its gate for a
#            named asset.  These are the project's build steps, not toolkit capabilities.
#
# The split is authored here, not inferred: a keyword scan cannot tell "the default mod_id" from
# "a model the project shipped", and guessing would let a content name leak back into the engine
# without a reviewer seeing it. Adding a project command means adding its name to this set.
PROJECT_COMMANDS: frozenset[str] = frozenset({
    "source-view", "export-source",
    "prepare-brewing", "prepare-brewing-gui", "prepare-entryway", "prepare-paintings",
    "prepare-planter", "prepare-piano", "prepare-party-lights", "prepare-currency",
    "prepare-rope", "prepare-basket", "prepare-wardrobe", "prepare-instruments",
    "prepare-wardrobe-gui", "preview-currency-icons", "preview-wardrobe-icon",
    "preview-basket-icon",
    "gate-assets", "gate-bounds", "gate-slices", "gate-particles", "gate-lang", "gate-tab", "gate-jar",
    "gate-party-lights", "gate-piano-keys", "gate-instruments", "gate-entryway", "gate-currency",
    "gate-wardrobe", "gate-rope", "gate-basket", "gate-outdoor", "gate-collision", "gate-references", "gate-recolor",
    "gate-variant-labels-data",
    "ship", "shot", "sweep", "compare", "preview-model", "preview-collision",
    "preview-multiblock-collision",
    "build-book-stage-models", "build-seamless-table-models", "build-bulletin-paper-assets",
    "prepare-globe-render-parts", "prepare-mirror-models", "prepare-one-cell-canopy-parts",
    "prepare-shallow-bridge", "gen-party-lights-dial", "compose-table-state",
    "preview-bulletin-notice-screen", "preview-bulletin-pages", "preview-bulletin-page-variants",
    "piano-art-brief",
})


def owner(command: Command) -> str:
    """'project' for a command that encodes this mod's content, 'engine' for one that does not."""
    return "project" if command.name in PROJECT_COMMANDS else "engine"


def engine_commands() -> tuple[Command, ...]:
    return tuple(command for command in COMMANDS if owner(command) == "engine")


def project_commands() -> tuple[Command, ...]:
    return tuple(command for command in COMMANDS if owner(command) == "project")

