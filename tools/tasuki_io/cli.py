"""Command line for the IO checker; run through tools/io_check.py.

    io_check.py check DESCRIPTION --bindings DIR... [--set NAME=VALUE...]
                [--lock FILE [--update-lock]] [--report FILE] [--dot FILE]
                [--mermaid FILE] [--cpp FILE [--namespace NS]] [--json FILE]
                [--depfile FILE]
    io_check.py list-bindings --bindings DIR...
    io_check.py signatures --out FILE

`check` exits 1 with compiler-style diagnostics on stderr. Outputs are
written only after every check passes, and only when their content changes,
so an unchanged description does not trigger rebuilds.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

from . import lock as io_lock
from .bindings import BINDING_MARKER, HEADER_SUFFIXES, INTERFACES_FILE, discover, \
    is_chip_description, load_interfaces
from .conversions import CONVERSIONS_FILE, library as conversions_library, signature_test
from .diagnostics import IoError
from .elaborated import dumps
from .gen_cpp import generate
from .graph import dot, mermaid
from .model import Model, build
from .provenance import header, inputs
from .resolve import parse_assignments, resolve
from .signals import budget_lines, describe
from .types import show
from .units import ROOT, UNITS_FILE

PACKAGE = Path(__file__).resolve().parent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="io_check.py", description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="check a description and write outputs")
    check.add_argument("description", type=Path)
    check.add_argument("--bindings", type=Path, nargs="+", required=True,
                       help="directories whose headers hold bindings")
    check.add_argument("--set", dest="assignments", action="append", default=[],
                       metavar="NAME=VALUE", help="build variable, e.g. board=nucleo-h563zi")
    check.add_argument("--include", dest="includes", type=Path, action="append", default=[],
                       help="a further description to include (a fixture's IO)")
    check.add_argument("--lock", type=Path, help="io.lock with stable node IDs")
    check.add_argument("--update-lock", action="store_true",
                       help="assign IDs to new nodes and rewrite the lock")
    check.add_argument("--report", type=Path)
    check.add_argument("--dot", type=Path)
    check.add_argument("--mermaid", type=Path)
    check.add_argument("--cpp", type=Path, help="generated C++ header (gen::Io)")
    check.add_argument("--json", type=Path, help="elaborated model (io.json)")
    check.add_argument("--namespace", default="app",
                       help="application namespace for --cpp (default app)")
    check.add_argument("--depfile", type=Path, help="Make-style dependencies for the first output")
    listing = commands.add_parser("list-bindings", help="list bindings in directories")
    listing.add_argument("--bindings", type=Path, nargs="+", required=True)
    signatures = commands.add_parser("signatures", help="C++ checks of conversions.yaml "
                                     "against lib/io/convert.hpp")
    signatures.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "list-bindings":
            return _list(args)
        if args.command == "signatures":
            _write(args.out, signature_test(conversions_library()))
            return 0
        return _check(args)
    except IoError as problem:
        print(problem, file=sys.stderr)
        count = len(problem.diagnostics)
        print(f"{count} error{'s' if count != 1 else ''}", file=sys.stderr)
        return 1


def _list(args) -> int:
    bindings = discover(args.bindings, load_interfaces())
    for compatible in sorted(bindings):
        binding = bindings[compatible]
        driver = binding.driver.type if binding.driver else "-"
        print(f"{compatible:24} {binding.path}:{binding.location.line}  {driver}")
    return 0


def _check(args) -> int:
    interfaces = load_interfaces()
    bindings = discover(args.bindings, interfaces)
    description = resolve(args.description, parse_assignments(args.assignments), args.includes)
    model = build(description, bindings, interfaces)
    for warning in model.warnings:
        print(warning, file=sys.stderr)
    ids: dict[str, int] = {}
    signal_ids: dict[str, int] = {}
    if args.lock:
        current = io_lock.load(args.lock)
        updated, changed = io_lock.check(model, current, str(_shown(args.lock)),
                                         args.update_lock)
        if changed:
            args.lock.write_text(updated.text(), encoding="utf-8")
            print(f"updated {_shown(args.lock)}", file=sys.stderr)
        ids = updated.nodes
        signal_ids = updated.signals
    used = inputs(model) + ([str(_shown(args.lock))] if args.lock else [])
    outputs = []
    if args.report:
        _write(args.report, report(model, ids, sorted(used), signal_ids))
        outputs.append(args.report)
    if args.dot:
        _write(args.dot, dot(model))
        outputs.append(args.dot)
    if args.mermaid:
        _write(args.mermaid, mermaid(model))
        outputs.append(args.mermaid)
    if args.cpp:
        _write(args.cpp, generate(model, ids, args.namespace,
                                  str(_shown(args.lock)) if args.lock else None, signal_ids))
        outputs.append(args.cpp)
    if args.json:
        _write(args.json, dumps(model, ids, signal_ids, sorted(used)))
        outputs.append(args.json)
    if args.depfile:
        if not outputs:
            raise SystemExit("--depfile needs --report, --dot or --mermaid")
        _write(args.depfile, _depfile(outputs[0], model, args))
    return 0


def _shown(path: Path) -> Path:
    try:
        return Path(path).resolve().relative_to(ROOT)
    except ValueError:
        return Path(path)


def _write(path: Path, text: str) -> None:
    path = Path(path)
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def dependencies(model: Model, args) -> list[Path]:
    """Every file that can change the result: a superset of the provenance inputs."""
    paths = {ROOT / name for name in model.description.files}
    for directory in args.bindings:
        paths |= {path.resolve() for path in Path(directory).iterdir()
                  if path.is_file() and (path.suffix in HEADER_SUFFIXES
                                         or is_chip_description(path))}
    paths |= {UNITS_FILE, INTERFACES_FILE, CONVERSIONS_FILE}
    paths |= set(PACKAGE.glob("*.py"))
    if args.lock and Path(args.lock).exists():
        paths.add(Path(args.lock).resolve())
    return sorted(paths)


def _depfile(target: Path, model: Model, args) -> str:
    def escape(path) -> str:
        return str(path).replace(" ", "\\ ")
    deps = " \\\n  ".join(escape(path) for path in dependencies(model, args))
    return f"{escape(target)}: \\\n  {deps}\n"


def report(model: Model, ids: dict[str, int], used: list[str],
           signal_ids: dict[str, int] | None = None) -> str:
    description = model.description
    out = [header("report", used, "#"), "\n"]
    out.append(f"description: {description.root}\n")
    settings = ", ".join(f"{name}={','.join(value) if isinstance(value, list) else value}"
                         for name, value in sorted(description.assignment.items()))
    out.append(f"build: {settings or '(no build variables)'}\n\n")
    out.append("nodes (init order):\n")
    width = max((len(path) for path in model.devices), default=4)
    for path in model.order:
        device = model.devices[path]
        identity = f"id {ids[path]}" if path in ids else "id -"
        when = "" if device.node.when is True else f"  when {device.node.when}"
        out.append(f"  {device.init_index:3}  {path:{width}}  {identity:7}  "
                   f"{device.compatible}{when}\n")
    out.append("\nconnections:\n")
    rows = 0
    for path in model.order:
        for connection in model.devices[path].connections.values():
            rows += 1
            target = str(connection.provider) if connection.provider else \
                f"(unconnected: {connection.note})"
            fields = ", ".join(f"{name}=" + (f"0x{value:02x}" if name == "address" else show(value))
                               for name, value in connection.attachment.items())
            out.append(f"  {path}.{connection.port} -> {target}"
                       + (f"  [{fields}]" if fields else "") + "\n")
    if not rows:
        out.append("  (none)\n")
    out.append("\nclaims:\n")
    claims = sorted((claim.key[-1] if claim.kind != "line" else ".".join(map(str, claim.key[1:])),
                     claim.kind, f"{claim.owner}.{claim.what}")
                    for device in model.devices.values() for claim in device.claims)
    for what, kind, owner in claims:
        out.append(f"  {kind:8} {what:16} {owner}\n")
    if not claims:
        out.append("  (none)\n")
    if model.signals or description.removed_signals:
        signal_ids = signal_ids or {}
        out.append("\nsignals:\n")
        width = max((len(path) for path in model.signals), default=4)
        for path, signal in model.signals.items():
            identity = f"id {signal_ids[path]}" if path in signal_ids else "id -"
            out.append(f"  {signal.index:3}  {path:{width}}  {identity:7}  {signal.channel}  "
                       f"{describe(signal)}\n")
        if not model.signals:
            out.append("  (none)\n")
        out.append("\nsampling budget (check 11):\n")
        lines = budget_lines(model)
        out += [line + "\n" for line in lines] or ["  (no bus-sampled signals)\n"]
    out.append("\nabsent from this build:\n")
    for path, removed in description.removed.items():
        out.append(f"  {path}: {removed.reason}\n")
    for path, removed in description.removed_signals.items():
        out.append(f"  signal {path}: {removed.reason}\n")
    if not description.removed and not description.removed_signals:
        out.append("  (none)\n")
    return "".join(out)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
