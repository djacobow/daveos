"""Compiler-style diagnostics with source locations."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Location:
    """1-based line and column in a source file."""
    file: str
    line: int
    column: int

    def __str__(self) -> str:
        return f"{self.file}:{self.line}:{self.column}"


@dataclass(frozen=True)
class Note:
    location: Location | None
    message: str


@dataclass(frozen=True)
class Diagnostic:
    location: Location | None
    message: str
    notes: tuple[Note, ...] = field(default_factory=tuple)
    severity: str = "error"

    def __str__(self) -> str:
        lines = [_line(self.location, self.severity, self.message)]
        lines += ["  " + _line(note.location, "note", note.message) for note in self.notes]
        return "\n".join(lines)


def _line(location: Location | None, severity: str, message: str) -> str:
    prefix = f"{location}: " if location else ""
    return f"{prefix}{severity}: {message}"


class IoError(Exception):
    """One or more diagnostics; the checker stops at the failing stage."""

    def __init__(self, diagnostics: list[Diagnostic] | Diagnostic):
        if isinstance(diagnostics, Diagnostic):
            diagnostics = [diagnostics]
        self.diagnostics = list(diagnostics)
        super().__init__("\n".join(str(d) for d in self.diagnostics))


def error(location: Location | None, message: str, *notes: Note) -> IoError:
    return IoError(Diagnostic(location, message, tuple(notes)))
