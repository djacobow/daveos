#!/usr/bin/env python3
"""Check Tasuki target descriptions and resolve builds (targets/, docs/spec/targets.md).

    target.py check                      check every description
    target.py list                       boards: chip, vendor package, console,
                                         bootloader, fixtures, features refused
    target.py meson --platform stm32 --board nucleo-h563zi --features uart,usb,health
                    [--bootloader] [--fixture bench-h563]
                                         resolved values for meson.build
    target.py meson --app app.io.yaml [--board ...] [--features ...] [--fixture ...]
                                         the same for an application: its `target:`
                                         section and devices give platform, board,
                                         fixture and features; options override
                                         (docs/spec/apps.md)
    target.py header --board nucleo-h563zi --output target.hpp
                                         the board's C++ facts
"""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tasuki_io.diagnostics import IoError  # noqa: E402
from tasuki_io import targets  # noqa: E402


def describe(loaded, board):
    """What a board offers, for choosing one: chip, console, what it refuses,
    fixtures."""
    chip = loaded.chips[board.chip]
    family = loaded.families[chip.family]
    ram = sum(region.size for region in chip.ram) // 1024
    ports = ", ".join(
        f"{name} {port['instance']}"
        + (f" ({port['tx']} TX / {port['rx']} RX)" if "tx" in port else "")
        for name, port in board.console.items())
    boot = ("A/B, " + f"{board.bootloader.reservation // 1024} KiB bootloader"
            if board.bootloader else "none")
    fixtures = [name for name, fixture in loaded.fixtures.items() if fixture.board == board.name]
    return [f"{board.name}: {chip.name} ({chip.family}, {family.vendor})",
            f"    flash {targets.flash_summary(chip)}; RAM {ram} KiB",
            f"    console ports: {ports}",
            f"    bootloader: {boot}",
            f"    fixtures: {', '.join(fixtures) or 'none'}"] + [
            f"    no {name}: {reason}" for name, reason in targets.unavailable(loaded, board).items()]


def app_lines(loaded, args):
    """Resolve an application: its description, then any option overrides.

    Features are `target.features`, the option's (`--features`, which only
    adds), and those the app's and fixture's devices need for that build
    (resolved to a fixed point, targets.implied_features). Resolution then
    adds each feature's required features (docs/spec/apps.md#feature-resolution)."""
    request = targets.app_request(args.app)
    board_name = targets.board_name(args.board) if args.board else request.board
    if request.platform == "stm32" and not board_name:
        raise IoError(targets.error(None, f"{args.app}: target names no board"))
    fixture_name = args.fixture or request.fixture
    board = loaded.boards.get(board_name) if request.platform == "stm32" else None
    fixture = loaded.fixtures.get(fixture_name) if fixture_name else None
    added = [name for name in args.features.split(",") if name]
    implied = ({} if request.platform == "stm32" and board is None else  # reported below
               targets.implied_features(loaded, args.app, board, fixture,
                                        request.features + added))
    sources: dict[str, str] = {}
    for name in request.features:
        sources.setdefault(name, "target.features")
    for name in added:
        sources.setdefault(name, "--features")
    for name, why in implied.items():
        sources.setdefault(name, why)
    resolved = targets.resolve(loaded, request.platform, board_name if board else None,
                               list(sources), args.bootloader or request.bootloader,
                               fixture_name, sources)
    devices = len(targets._devices(args.app))
    return (targets.meson_lines(loaded, resolved) + [f"input {args.app.resolve()}"]
            + [f"implied {name}" for name in implied] + [f"app_devices {devices}"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    commands.add_parser("list")
    meson = commands.add_parser("meson")
    meson.add_argument("--platform", required=True)
    meson.add_argument("--board")
    meson.add_argument("--features", default="")
    meson.add_argument("--bootloader", action="store_true")
    meson.add_argument("--fixture", default="")
    meson.add_argument("--app", type=Path, help="an application description (app.io.yaml)")
    generated = commands.add_parser("header")
    generated.add_argument("--board", required=True)
    generated.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        # An app's own board is a directory: --board's, else the description's.
        own = args.board if getattr(args, "board", None) else None
        if own is None and getattr(args, "app", None) is not None:
            own = targets.app_request(args.app).board_directory
        loaded = targets.load_for(own)
        if args.command == "check":
            print(f"{len(loaded.boards)} boards, {len(loaded.chips)} chips, "
                  f"{len(loaded.families)} families, {len(loaded.fixtures)} fixtures, "
                  f"{len(loaded.features)} features: ok")
        elif args.command == "list":
            for board in loaded.boards.values():
                print("\n".join(describe(loaded, board)))
        elif args.command == "header":
            name = targets.board_name(args.board)
            if name not in loaded.boards:
                raise IoError(targets.error(None, f"unknown board '{args.board}'"))
            text = targets.header(loaded, name)
            if not args.output.exists() or args.output.read_text() != text:
                args.output.write_text(text)
        elif args.app is not None:
            print("\n".join(app_lines(loaded, args)))
        else:
            requested = [name for name in args.features.split(",") if name]
            board = (targets.board_name(args.board) if args.board else
                     targets.DEFAULT_BOARD if args.platform == "stm32" else None)
            resolved = targets.resolve(loaded, args.platform, board, requested,
                                       args.bootloader, args.fixture,
                                       {name: "-Dfeatures" for name in requested})
            print("\n".join(targets.meson_lines(loaded, resolved)))
    except IoError as problem:
        print(problem, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
