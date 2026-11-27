#!/usr/bin/env python3
"""Check DaveOS target descriptions and resolve builds (targets/, docs/design/targets.md).

    target.py check                      check every description
    target.py list                       boards with their chip and family
    target.py meson --platform stm32 --board nucleo-h563zi --features default,ssd1306
                    [--bootloader] [--fixture bench-h563]
                                         resolved values for meson.build
    target.py header --board nucleo-h563zi --output target.hpp
                                         the board's C++ facts
"""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from daveos_io.diagnostics import IoError  # noqa: E402
from daveos_io import targets  # noqa: E402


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
    generated = commands.add_parser("header")
    generated.add_argument("--board", required=True)
    generated.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        loaded = targets.load()
        if args.command == "check":
            print(f"{len(loaded.boards)} boards, {len(loaded.chips)} chips, "
                  f"{len(loaded.families)} families, {len(loaded.fixtures)} fixtures, "
                  f"{len(loaded.features)} features: ok")
        elif args.command == "list":
            for board in loaded.boards.values():
                chip = loaded.chips[board.chip]
                print(f"{board.name}: {chip.name} ({chip.family}; "
                      f"{targets.flash_summary(chip)})")
        elif args.command == "header":
            if args.board not in loaded.boards:
                raise IoError(targets.error(None, f"unknown board '{args.board}'"))
            text = targets.header(loaded, args.board)
            if not args.output.exists() or args.output.read_text() != text:
                args.output.write_text(text)
        else:
            requested = [name for name in args.features.split(",") if name]
            resolved = targets.resolve(loaded, args.platform, args.board, requested,
                                       args.bootloader, args.fixture)
            print("\n".join(targets.meson_lines(loaded, resolved)))
    except IoError as problem:
        print(problem, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
