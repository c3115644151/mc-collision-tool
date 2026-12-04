"""Entry point: python -m mcmodel <command>.

The toolkit is a pipeline, so this is a dispatcher and nothing else. Each command runs the script
that already implements it, with the project root as the working directory, using the interpreter
that has Pillow installed. Duplicating logic here would create a second source of truth.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


def _repo_root() -> Path:
    """The checkout this file belongs to, in either layout.

    Inside a mod checkout the toolkit sits at <mod>/tools/, so the root is two levels up from
    mcmodel/. In the toolkit's own repository mcmodel/ is at the root. Fixed parents[N] breaks one
    of the two, and the command table then reports every script as missing.
    """
    here = Path(__file__).resolve()
    for candidate in here.parents:
        if (candidate / "tools" / "deploy").is_dir():
            return candidate
        if (candidate / "deploy").is_dir() and (candidate / "mcmodel").is_dir():
            return candidate
    return here.parents[2]


ROOT = _repo_root()
_TOOLKIT = (ROOT / "tools") if (ROOT / "tools" / "deploy").is_dir() else ROOT
DEPLOY = _TOOLKIT / "deploy"
GATES = _TOOLKIT / "engine" / "gates"


def _mod_root(root: Path) -> Path:
    """The mod checkout: root itself when it holds src/main, otherwise the parent that does.

    Inside a mod checkout the toolkit is <mod>/tools/, so ROOT is the toolkit and the project is one
    level up. In the toolkit's own repository there is no project: the path comes back unchanged and
    project-owned scripts simply are not there.
    """
    if (root / "src" / "main").is_dir():
        return root
    if (root.parent / "src" / "main").is_dir():
        return root.parent
    return root


PROJECT_ROOT = _mod_root(ROOT)
# The project's own content pipeline, as opposed to the reusable toolkit. Project-owned scripts run
# with the mod checkout as their working directory: tools are not content, and content is not tools.
PROJECT_PIPELINE = PROJECT_ROOT / "scripts/pipeline"
#: Where a project's own scripts may live, in the order the package layout is expected to fill up.
#: A project moves its generators category by category; the flat directory stays last so a checkout
#: halfway through the move keeps resolving every command.
PROJECT_SCRIPT_DIRS = (
    PROJECT_ROOT / "pipeline",
    PROJECT_ROOT / "pipeline" / "generators",
    PROJECT_ROOT / "pipeline" / "installers",
    PROJECT_ROOT / "pipeline" / "preview",
    PROJECT_ROOT / "pipeline" / "audits",
    PROJECT_ROOT / "pipeline" / "reports",
    PROJECT_ROOT / "pipeline" / "tests",
    PROJECT_PIPELINE,
)

from .registry import (BY_NAME, ICON_READERS, MODEL_WRITERS, NORMALIZERS, STAGES, gate_commands,
                       owner, stage_commands)


def interpreter() -> str:
    """Prefer the project venv: the gates need Pillow, and the system Python may not have it."""
    for base in (PROJECT_ROOT, ROOT):
        venv = base / ".venv/Scripts/python.exe"
        if venv.exists():
            return str(venv)
    return sys.executable


def gradle_version(root: Path) -> str | None:
    """The version the wrapper would download, read from its own properties file."""
    properties = root / "gradle" / "wrapper" / "gradle-wrapper.properties"
    if not properties.is_file():
        return None
    for line in properties.read_text(encoding="utf-8").splitlines():
        if "distributionUrl" in line and "gradle-" in line:
            tail = line.split("gradle-", 1)[1]
            return tail.split("-", 1)[0].strip()
    return None


def unpacked_gradle(root: Path, dists: Path | None = None) -> Path | None:
    """The wrapper's own distribution, when it is already unpacked.

    A leftover `gradle-<v>-bin.zip.lck` makes `gradlew.bat` die before it starts (Windows reports
    "access denied" on a file whose delete is pending), yet the unpacked distribution next to it
    works. Preferring it when it is present removes a failure mode that looks like a broken
    Gradle install and blocks every Gradle-backed gate on the machine.
    """
    version = gradle_version(root)
    if not version:
        return None
    if dists is None:
        home = Path(os.environ.get("GRADLE_USER_HOME") or (Path.home() / ".gradle"))
        dists = home / "wrapper" / "dists"
    binary = "gradle.bat" if sys.platform == "win32" else "gradle"
    # 真实布局是 dists/gradle-<v>-bin/<hash>/gradle-<v>/bin/gradle(.bat)，多一层版本目录。
    for candidate in sorted(dists.glob(f"gradle-{version}-*/**/bin/{binary}")):
        if candidate.is_file():
            return candidate
    return None


def script_path(script: str) -> Path:
    """Where a command's script lives: the project pipeline, then the toolkit (either layout)."""
    for base in PROJECT_SCRIPT_DIRS + (GATES, DEPLOY):
        candidate = base / script
        if candidate.exists():
            return candidate
    return DEPLOY / script


def normalise_after(name: str) -> int:
    """A generator run on its own has to leave the tree the way the batch would.

    The batch runs the normalisers as a phase, so a generator that is part of a full build does not
    need this. A single run does: without it the models it just rewrote keep the artist's atlas
    reference and the next gate reports a content bug that is really a missing pipeline step.
    """
    if name not in MODEL_WRITERS:
        return 0
    follow = BY_NAME.get("norm-particles")
    if follow is None:
        return 0
    print("\n=== norm-particles (after a single generator run) ===")
    return run_script(follow.script, list(follow.default_args), follow.verb)


def run_script(script: str, extra: list[str], verb: tuple[str, ...] = ()) -> int:
    extra = list(verb) + list(extra)
    if script.startswith("gradle:"):
        # A couple of commands are Gradle tasks, not scripts: the artefact they produce (a jar) is
        # the thing under test, so re-implementing the packaging here would test something else.
        task = script.split(":", 1)[1]
        launcher = unpacked_gradle(PROJECT_ROOT)
        if launcher is not None:
            # 已解开的分发就在旁边，wrapper 只是多一次锁文件检查；锁文件一旦卡住，wrapper 直接死。
            print(f"gradle: using unpacked {launcher.parent.parent.name} "
                  f"(wrapper lock files are not consulted)", file=sys.stderr)
            command = ["cmd", "/c", str(launcher), "--offline", "--console=plain", task] + extra
        else:
            wrapper = PROJECT_ROOT / ("gradlew.bat" if sys.platform == "win32" else "gradlew")
            # gradlew.bat is a batch file: CreateProcess cannot run it directly, so it needs cmd /c.
            command = ["cmd", "/c", str(wrapper), "--offline", "--console=plain", task] + extra
        return subprocess.run(command, cwd=PROJECT_ROOT).returncode
    path = script_path(script)
    if not path.exists():
        print(f"missing script: {path}", file=sys.stderr)
        return 2
    if script.endswith(".ps1"):
        command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(path)] + extra
    else:
        command = [interpreter(), str(path)] + extra
    # A project-owned script expects the mod checkout as cwd; an engine script works in the toolkit.
    project_owned = path.parent in PROJECT_SCRIPT_DIRS
    # Both layouts get the same treatment: the runner supplies the import roots, so neither an engine
    # script nor a project script has to insert them itself. A project script additionally needs its
    # own checkout on the path, because its package (`pipeline.*`) lives at the project root.
    roots = [str(_TOOLKIT), str(_TOOLKIT / "common")]
    if project_owned:
        roots.insert(0, str(PROJECT_ROOT))
    existing = os.environ.get("PYTHONPATH", "")
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(roots + ([existing] if existing else [])))
    return subprocess.run(command, cwd=PROJECT_ROOT if project_owned else ROOT, env=env).returncode


def expand(commands: list) -> list:
    """Put every prerequisite before the command that reads its output, once."""
    ordered: list = []
    seen: set[str] = set()

    def visit(command) -> None:
        if command.name in seen:
            return
        for dependency in command.requires:
            visit(BY_NAME[dependency])
        seen.add(command.name)
        ordered.append(command)

    for command in commands:
        visit(command)
    return ordered


def describe(universal_only: bool = False) -> None:
    """Print the command table; --universal hides the commands that encode this mod's content."""
    for stage in STAGES:
        commands = tuple(
            command for command in stage_commands(stage)
            if not universal_only or owner(command) == "engine"
        )
        if not commands:
            continue
        print(f"\n{stage}  ({len(commands)})")
        for command in commands:
            marks = []
            if command.ci:
                marks.append("gate")
            if command.needs_game:
                marks.append("needs game")
            if not command.batch and command.args:
                marks.append("needs args")
            if not universal_only:
                marks.append(owner(command))
            suffix = f"  [{', '.join(marks)}]" if marks else ""
            print(f"  {command.name:22} {command.summary}{suffix}")
            if command.args:
                print(f"  {'':22} args: {' '.join(command.args)}")


def doctor() -> int:
    """Report the facts a run depends on, instead of failing somewhere deep in a gate."""
    print(f"toolkit      {ROOT}")
    print(f"project      {PROJECT_ROOT}")
    checks: list[tuple[str, bool, str]] = []
    python = interpreter()
    checks.append(("python", True, python))
    pillow = subprocess.run([python, "-c", "import PIL; print(PIL.__version__)"],
                            capture_output=True, text=True)
    checks.append(("pillow", pillow.returncode == 0, (pillow.stdout or pillow.stderr).strip()))
    node = shutil.which("node")
    checks.append(("node", node is not None, node or "not on PATH (needed for observe)"))
    bridge = PROJECT_ROOT / "tools/mcpfabric/call-tool.mjs"
    checks.append(("bridge script", bridge.exists(), str(bridge)))
    build = PROJECT_ROOT / "build.gradle"
    checks.append(("gradle project", build.exists(), str(build)))
    models = PROJECT_ROOT / "artwork/model_sources"
    count = len(list(models.rglob("*.bbmodel"))) if models.exists() else 0
    checks.append(("source models", count > 0, f"{count} .bbmodel under {models}"))
    bad = 0
    for name, ok, detail in checks:
        print(f"  {'ok  ' if ok else 'FAIL'} {name:14} {detail}")
        bad += 0 if ok else 1
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print("usage: python -m mcmodel <command> [args...]\n")
        describe()
        return 0

    head, rest = argv[0], argv[1:]

    if head == "list":
        unknown = [item for item in rest if item != "--universal"]
        if unknown:
            print(f"list: unknown argument {unknown[0]!r}; the only flag is --universal")
            return 2
        describe(universal_only="--universal" in rest)
        return 0
    if head == "doctor":
        return doctor()
    if head == "gate":
        rebuild = "--no-build" not in rest
        rest = [item for item in rest if item != "--no-build"]
        targets = [BY_NAME[item] for item in rest] if rest else list(gate_commands())
        if rebuild and not rest:
            # A full gate run has to start from regenerated resources: every generator rewrites src
            # models, and the normalisers only clean what they find there. Running the whole batch
            # build first is what build.gradle gets from the processResources chain. A single gate
            # does not, so it declares its own requires instead of rebuilding the world.
            batch = [command for command in stage_commands("build") if command.batch]
            # Generators, then normalisers, then the icon previews that read normalised icons: a phase
            # that runs early reads output the next phase is about to replace.
            batch.sort(key=lambda command: 1 if command.name in NORMALIZERS
                       else 2 if command.name in ICON_READERS else 0)
            ordered = list({command.name: command for command in batch + expand(targets)}.values())
            print(f"rebuilding {len(batch)} build commands before {len(targets)} gates")
        else:
            ordered = expand(targets)
            if not rebuild:
                # --no-build means the resources are already where they belong: honour that for the
                # requires too, or a gate that names a build step still regenerates the tree.
                skipped = [command for command in ordered if command.stage == "build"]
                ordered = [command for command in ordered if command.stage != "build"]
                if skipped:
                    print(f"skipping {len(skipped)} build command(s): "
                          + ", ".join(command.name for command in skipped))
        failures = []
        for command in ordered:
            print(f"\n=== {command.name} ===")
            if run_script(command.script, list(command.default_args), command.verb) != 0:
                failures.append(command.name)
                if command.stage == "gate" and len(targets) == 1:
                    break
        gates = [command.name for command in ordered if command.stage == "gate"]
        print("\n" + (f"{len(failures)} gate(s) failed: {', '.join(failures)}" if failures
                       else f"all {len(gates)} gates passed"))
        return 1 if failures else 0
    if head == "run":
        if not rest:
            print("run needs a command name; python -m mcmodel list", file=sys.stderr)
            return 2
        name, extra = rest[0], rest[1:]
        command = BY_NAME.get(name)
        if command is None:
            print(f"unknown command: {name}\n", file=sys.stderr)
            describe()
            return 2
        code = run_script(command.script, extra or list(command.default_args), command.verb)
        return code if code else normalise_after(name)

    command = BY_NAME.get(head)
    if command is None:
        print(f"unknown command: {head}\n", file=sys.stderr)
        describe()
        return 2
    code = run_script(command.script, rest or list(command.default_args), command.verb)
    return code if code else normalise_after(command.name)


if __name__ == "__main__":
    raise SystemExit(main())
