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
Signals have their own ID space under `signals:` (and `retired: signals:`),
with the same rules; a signal's `renamed_from` keeps its ID.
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
    signals: dict[str, int] = field(default_factory=dict)
    retired_signals: list[int] = field(default_factory=list)

    def next_id(self) -> int:
        used = set(self.nodes.values()) | set(self.retired)
        return max(used, default=0) + 1

    def next_signal_id(self) -> int:
        used = set(self.signals.values()) | set(self.retired_signals)
        return max(used, default=0) + 1

    def text(self) -> str:
        lines = ["# Stable IO identities; see tools/daveos_io/lock.py. Update with",
                 "# --update-lock and review the diff. Never renumber or reuse IDs.",
                 f"lock: {LOCK_FORMAT}", "nodes:" + (" {}" if not self.nodes else "")]
        lines += [f"  {path}: {number}" for path, number in
                  sorted(self.nodes.items(), key=lambda item: item[1])]
        if self.signals or self.retired_signals:
            lines.append("signals:")
            lines += [f"  {path}: {number}" for path, number in
                      sorted(self.signals.items(), key=lambda item: item[1])]
        lines.append("retired:")
        lines.append("  nodes: [" + ", ".join(str(n) for n in sorted(self.retired)) + "]")
        if self.signals or self.retired_signals:
            lines.append("  signals: [" + ", ".join(str(n) for n in
                                                    sorted(self.retired_signals)) + "]")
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
    seen: dict[str, dict[int, object]] = {"nodes": {}, "signals": {}}
    for section, target in (("nodes", lock.nodes), ("signals", lock.signals)):
        entries = mapping(root.get(section), section) if section in root else None
        for name, value in entries.entries if entries is not None else []:
            number = _id(value)
            if number in seen[section]:
                raise error(value.location, f"ID {number} is assigned twice in {section}",
                            Note(seen[section][number], "first assigned here"))
            seen[section][number] = value.location
            target[name.value] = number
    if "retired" in root:
        body = mapping(root.get("retired"), "retired")
        known_keys(body, ("nodes", "signals"), "retired")
        for section, target in (("nodes", lock.retired), ("signals", lock.retired_signals)):
            for item in sequence(body.get(section)).items if section in body else []:
                number = _id(item)
                if number in seen[section]:
                    raise error(item.location, f"retired ID {number} is still assigned",
                                Note(seen[section][number], "assigned here"))
                target.append(number)
    return lock


def _id(node) -> int:
    text = scalar(node).value
    if not text.isdigit() or not 1 <= int(text) <= MAX_ID:
        raise error(node.location, f"an ID is an integer from 1 to {MAX_ID}, got '{text}'")
    return int(text)


def check(model, lock: Lock, lock_path: str, update: bool) -> tuple[Lock, bool]:
    """Apply check 12. Returns the (possibly updated) lock and whether it changed."""
    updated = Lock(dict(lock.nodes), list(lock.retired), dict(lock.signals),
                   list(lock.retired_signals))
    problems: list[Diagnostic] = []
    changed = False
    items = [("node", path, device.node, updated.nodes, updated.next_id)
             for path, device in model.devices.items()]
    items += [("signal", path, signal.node, updated.signals, updated.next_signal_id)
              for path, signal in model.signals.items()]
    for what, path, node, table, next_id in items:
        entry = node.entries.get("renamed_from")
        if path in table:
            if entry is not None:
                problems.append(Diagnostic(entry.defined, f"'{path}' already has an ID; remove "
                                           "renamed_from"))
            continue
        old = scalar(entry.value).value if entry is not None else None
        if old is not None and old not in table:
            problems.append(Diagnostic(entry.defined, f"renamed_from '{old}' is not in "
                                       f"{lock_path}"))
            continue
        if not update:
            how = f"renamed from '{old}'" if old else "new"
            problems.append(Diagnostic(node.location, f"{what} '{path}' ({how}) has no ID "
                                       f"in {lock_path}; run with --update-lock and review "
                                       "the diff"))
            continue
        table[path] = table.pop(old) if old else next_id()
        changed = True
    if problems:
        raise IoError(problems)
    return updated, changed
