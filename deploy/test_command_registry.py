"""Gate: the command table still describes the disk.

registry.py is hand-maintained. A rename, a deleted script, or a gate added without its
requires all leave the table looking healthy while the command it names is broken or runs
before the file it reads. This gate is the only thing that keeps the table honest.

It also enforces the two rules the table exists for:
  * a gate names what has to run before it (or says in notes why nothing does);
  * a command that needs a path is marked batch=False, so a full build never guesses one.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcmodel.cli import script_path  # noqa: E402
from mcmodel.registry import (  # noqa: E402
    BY_NAME, COMMANDS, ICON_READERS, MODEL_WRITERS, NORMALIZERS, STAGES, engine_commands, owner)
problems: list[str] = []

# In the toolkit's own repository there is no project checkout: project-owned scripts live in the
# mod repository and are simply absent here. Demanding them would make the toolkit's CI red for a
# file it is not supposed to ship.
STANDALONE = not (Path(__file__).resolve().parents[2] / "tools/deploy").is_dir()

names = [command.name for command in COMMANDS]
duplicates = {name for name in names if names.count(name) > 1}
for name in sorted(duplicates):
    problems.append(f"{name}: registered twice")

for command in COMMANDS:
    if command.stage not in STAGES:
        problems.append(f"{command.name}: unknown stage {command.stage!r}")
    if not command.summary.strip():
        problems.append(f"{command.name}: no summary; the table is the only documentation")
    if not command.script:
        problems.append(f"{command.name}: no script")
    elif not command.script.startswith("gradle:"):
        if STANDALONE and owner(command) == "project":
            pass  # the script belongs to the project; the mod repository's CI checks it there
        elif not script_path(command.script).is_file():
            problems.append(f"{command.name}: script {command.script} does not exist")
    if command.stage == "gate":
        if not command.requires and not command.notes.strip():
            problems.append(
                f"{command.name}: a gate must declare requires or explain in notes why it needs none; "
                "reading a file a generator has not written yet fails on the wrong assertion")
        for requirement in command.requires:
            if requirement not in BY_NAME:
                problems.append(f"{command.name}: requires unknown command {requirement!r}")
            elif requirement == command.name:
                problems.append(f"{command.name}: requires itself")
    if not command.batch and not (command.args or command.notes):
        problems.append(
            f"{command.name}: batch=False but args is empty; describe the required arguments so "
            "the command is not run bare")

# The ownership split is what makes "give this table to another mod" a real offer. Two ways it
# rots silently: a command is renamed and its name stays behind as a ghost in PROJECT_COMMANDS, or
# the engine set shrinks to nothing while every content command keeps the table looking full.
# normalisers rewrite generator output in place, so the batch order has to put them last; a name
# that left the table would silently drop that guarantee instead of failing.
for name in sorted(NORMALIZERS - set(names)):
    problems.append(f"{name}: listed as a normaliser but not in the table")
for name in sorted(MODEL_WRITERS):
    if name not in BY_NAME:
        problems.append(f"{name}: listed as a model writer but not in the table")
    elif BY_NAME[name].stage != "build":
        problems.append(f"{name}: a model writer must be a build command, not {BY_NAME[name].stage}")

for name in sorted(NORMALIZERS | ICON_READERS):
    if name in BY_NAME and BY_NAME[name].stage != "build":
        problems.append(f"{name}: a batch phase must be a build command, not {BY_NAME[name].stage}")
    if name in BY_NAME and not BY_NAME[name].batch:
        problems.append(f"{name}: a batch phase has to run without arguments")

# 项目表是外部的：它自己声明的命令必须能解析到脚本，否则就是坏数据，而不是工具表的问题。
for command in COMMANDS:
    if owner(command) == "project" and not command.script.startswith("gradle:"):
        if not STANDALONE and not script_path(command.script).is_file():
            problems.append(f"{command.name}: project script {command.script} does not exist")
if not engine_commands():
    problems.append("no engine command left: the table no longer describes generic capability")

if problems:
    print(f"{len(problems)} problem(s) in the command table:", file=sys.stderr)
    for problem in problems:
        print(f"  {problem}", file=sys.stderr)
    raise SystemExit(1)

gates = sum(1 for command in COMMANDS if command.stage == "gate")
print(f"command table: {len(COMMANDS)} commands across {len(STAGES)} stages, {gates} gates, "
      f"{sum(1 for command in COMMANDS if not command.batch)} needing arguments.")
