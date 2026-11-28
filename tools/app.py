#!/usr/bin/env python3
"""Configure a DaveOS application's build (docs/design/apps.md).

    app.py setup BUILD [--app DIRECTORY] [--board BOARD] [--fixture FIXTURE]
                       [-- MESON-SETUP-ARGUMENTS...]

Reads `target:` from the app's app.io.yaml (DIRECTORY defaults to the current
directory), and for an STM32 board writes BUILD/daveos-board.ini: the board's
CPU and float-ABI flags as global compile and link arguments, so every
project in the build (the app's own libraries, other subprojects, DaveOS) is
compiled for the board's core. Then runs `meson setup BUILD DIRECTORY` with
DaveOS's toolchain cross file and that one, or reconfigures an existing build.
Meson keeps the flags a build was first configured with, so a board change
deletes BUILD and configures it afresh (pass any -D options again).

--board and --fixture override the description (and are passed on to DaveOS,
which checks that its board matches the cross file's). Further arguments after
`--` go to meson setup, for example `-Ddaveos:probe_serial=...`.

In your own project, run it from DaveOS once DaveOS is in subprojects/:

    meson subprojects download
    python3 subprojects/daveos/tools/app.py setup build
    meson compile -C build
"""
import argparse
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from daveos_io import targets  # noqa: E402
from daveos_io.diagnostics import IoError  # noqa: E402

TOOLCHAIN = ROOT / "meson/arm-none-eabi.ini"


def quoted(values):
    return "[" + ", ".join(repr(value) for value in values) + "]"


def cross_file(board_name: str, loaded) -> str:
    """The board's core flags and name, layered on the toolchain cross file."""
    board = loaded.boards[board_name]
    core = loaded.chips[board.chip].cores["main"]
    flags = core.flags() + ["-mthumb", f"-mfloat-abi={core.float_abi()}"]
    return (f"# Written by tools/app.py for {board.name} ({board.chip}), used with\n"
            f"# meson/arm-none-eabi.ini. Do not edit: re-run tools/app.py setup.\n"
            f"[built-in options]\n"
            f"c_args = {quoted(flags)}\n"
            f"cpp_args = {quoted(flags)}\n"
            f"c_link_args = {quoted(flags)}\n"
            f"cpp_link_args = {quoted(flags)}\n\n"
            f"[properties]\n"
            f"daveos_board = '{board.name}'\n")


def setup(args) -> int:
    app = Path(args.app).resolve()
    description = app / "app.io.yaml"
    if not description.is_file():
        raise SystemExit(f"no app.io.yaml in {app}")
    loaded = targets.load()
    request = targets.app_request(description)
    board = args.board or request.board
    build = Path(args.build).resolve()
    existing = (build / "meson-private/coredata.dat").exists()
    command = ["meson", "setup"]
    cross = build / "daveos-board.ini"
    text = None
    if request.platform == "stm32":
        if board not in loaded.boards:
            raise SystemExit(f"unknown board '{board}' (one of: {', '.join(sorted(loaded.boards))})")
        text = cross_file(board, loaded)
    if existing and text is not None and (not cross.is_file() or cross.read_text() != text):
        print(f"board changed: deleting {build} to configure it afresh", flush=True)
        shutil.rmtree(build)
        existing = False
    if existing:
        command.append("--reconfigure")
    command += [str(build), str(app)]
    if text is not None:
        build.mkdir(parents=True, exist_ok=True)
        cross.write_text(text)
        if not existing:
            command += ["--cross-file", str(TOOLCHAIN), "--cross-file", str(cross)]
        command.append(f"-Ddaveos:board={board}")
    if args.fixture:
        command.append(f"-Ddaveos:fixture={args.fixture}")
    command += args.meson
    print(shlex.join(command), flush=True)
    return subprocess.run(command, check=False).returncode


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    configure = commands.add_parser("setup", help="configure (or reconfigure) an app's build")
    configure.add_argument("build")
    configure.add_argument("--app", default=".", help="the app's directory (default: .)")
    configure.add_argument("--board", default="", help="override the description's board")
    configure.add_argument("--fixture", default="", help="override the description's fixture")
    argv = list(sys.argv[1:] if argv is None else argv)
    meson = argv[argv.index("--") + 1:] if "--" in argv else []
    args = parser.parse_args(argv[:argv.index("--")] if "--" in argv else argv)
    args.meson = meson
    try:
        return setup(args)
    except IoError as problem:
        print(problem, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
