"""Stable identities (check 12): io.lock.

    lock: daveos-io-lock/1
    nodes:
      mcu: 1
      i2c1: 2
    retired:
      nodes: [3]

Rules:
  * Every node present in the build needs an entry. A new node fails the
    check until `--update-lock` assigns it the next unused ID, so additions
    and renames always appear as a reviewed lock diff. CI never updates.
  * IDs are never reused: the next ID is one above every assigned or retired
    ID. Removing an entry by hand requires adding its ID to `retired`.
  * Entries for nodes absent from this build are kept: one lock serves every
    build variant (for example both boards), so absence is not an error.
  * `renamed_from: <old path>` on a node keeps the old path's ID; the update
    moves the entry to the new path.
Signal IDs (phase 4) use the same file and rules under `signals:`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .diagnostics import Diagnostic, IoError, Note, error
from .resolve import display
from .types import known_keys, mapping, scalar, sequence
from .yaml_strict import load_file

LOCK_FORMAT = "daveos-io-lock/1"
MAX_ID = 0xFFFF


@dataclass
class Lock:
    nodes: dict[str, int] = field(default_factory=dict)
    retired: list[int] = field(default_factory=list)

    def next_id(self) -> int:
        used = set(self.nodes.values()) | set(self.retired)
        return max(used, default=0) + 1

    def text(self) -> str:
        lines = ["# Stable IO identities; see tools/daveos_io/lock.py. Update with",
                 "# --update-lock and review the diff. Never renumber or reuse IDs.",
                 f"lock: {LOCK_FORMAT}", "nodes:" + (" {}" if not self.nodes else "")]
        lines += [f"  {path}: {number}" for path, number in
                  sorted(self.nodes.items(), key=lambda item: item[1])]
        lines.append("retired:")
        lines.append("  nodes: [" + ", ".join(str(n) for n in sorted(self.retired)) + "]")
        return "\n".join(lines) + "\n"


def load(path: Path) -> Lock:
    if not Path(path).exists():
        return Lock()
    root = mapping(load_file(path, display(path)), "lock file")
    known_keys(root, ("lock", "nodes", "signals", "retired"), "lock file")
    fmt = root.get("lock")
    if fmt is None or scalar(fmt).value != LOCK_FORMAT:
        raise error(root.location, f"a lock file starts with 'lock: {LOCK_FORMAT}'")
    lock = Lock()
    seen: dict[int, object] = {}
    nodes = mapping(root.get("nodes"), "nodes") if "nodes" in root else None
    for name, value in nodes.entries if nodes is not None else []:
        number = _id(value)
        if number in seen:
            raise error(value.location, f"ID {number} is assigned twice",
                        Note(seen[number], "first assigned here"))
        seen[number] = value.location
        lock.nodes[name.value] = number
    if "retired" in root:
        body = mapping(root.get("retired"), "retired")
        known_keys(body, ("nodes", "signals"), "retired")
        for item in sequence(body.get("nodes")).items if "nodes" in body else []:
            number = _id(item)
            if number in seen:
                raise error(item.location, f"retired ID {number} is still assigned",
                            Note(seen[number], "assigned here"))
            lock.retired.append(number)
    return lock


def _id(node) -> int:
    text = scalar(node).value
    if not text.isdigit() or not 1 <= int(text) <= MAX_ID:
        raise error(node.location, f"an ID is an integer from 1 to {MAX_ID}, got '{text}'")
    return int(text)


def check(model, lock: Lock, lock_path: str, update: bool) -> tuple[Lock, bool]:
    """Apply check 12. Returns the (possibly updated) lock and whether it changed."""
    updated = Lock(dict(lock.nodes), list(lock.retired))
    problems: list[Diagnostic] = []
    changed = False
    for path, device in model.devices.items():
        entry = device.node.entries.get("renamed_from")
        if path in updated.nodes:
            if entry is not None:
                problems.append(Diagnostic(entry.defined, f"'{path}' already has an ID; remove "
                                           "renamed_from"))
            continue
        old = scalar(entry.value).value if entry is not None else None
        if old is not None and old not in updated.nodes:
            problems.append(Diagnostic(entry.defined, f"renamed_from '{old}' is not in "
                                       f"{lock_path}"))
            continue
        if not update:
            how = f"renamed from '{old}'" if old else "new"
            problems.append(Diagnostic(device.node.location, f"node '{path}' ({how}) has no ID "
                                       f"in {lock_path}; run with --update-lock and review "
                                       "the diff"))
            continue
        updated.nodes[path] = updated.nodes.pop(old) if old else updated.next_id()
        changed = True
    if problems:
        raise IoError(problems)
    return updated, changed
