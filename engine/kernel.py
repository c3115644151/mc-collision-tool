"""The small vocabulary every engine module shares (see ARCHITECTURE.md).

Not a framework: a Workspace that resolves project paths once, a Report that gates and commands
speak through, and the error types the CLI maps to exit codes. Nothing here reads assets, starts a
server, or knows a project name.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from engine import project


class ToolchainError(Exception):
    """The caller can fix this: a missing file, a bad argument, a model the toolkit cannot read."""

    exit_code = 2


class ContractError(ToolchainError):
    """Shipped data violates the contract: a state with no model, a proxy pointing at nothing."""

    exit_code = 1


class UnsupportedModel(ToolchainError):
    """A model the engine deliberately refuses (an OBJ where a JSON model is required, a loader it
    cannot parse) -- reported, not crashed on."""

    exit_code = 3


@dataclass(frozen=True)
class Workspace:
    """A project checkout resolved once: the only thing an engine function needs to find files."""

    root: Path
    mod_id: str

    @classmethod
    def discover(cls, root: Path | None = None) -> "Workspace":
        return cls(root=Path(root) if root else project.ROOT, mod_id=project.mod_id())

    @property
    def assets(self) -> Path:
        return self.root / "src" / "main" / "resources" / "assets" / self.mod_id

    @property
    def block_models(self) -> Path:
        return self.assets / "models" / "block"

    @property
    def block_textures(self) -> Path:
        return self.assets / "textures" / "block"

    @property
    def artwork(self) -> Path:
        return project.artwork_root(root=self.root)

    @property
    def build(self) -> Path:
        return self.root / "build"


@dataclass
class Report:
    """What a gate or a command found, without deciding how to say it."""

    title: str = ""
    findings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def fail(self, message: str) -> None:
        self.findings.append(message)

    def note(self, message: str) -> None:
        self.notes.append(message)

    @property
    def ok(self) -> bool:
        return not self.findings

    def print(self) -> int:
        if self.title:
            print(self.title)
        for message in self.notes:
            print(f"  {message}")
        for message in self.findings:
            print(f"  FAIL {message}")
        return 0 if self.ok else 1