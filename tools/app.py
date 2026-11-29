#!/usr/bin/env python3
"""Configure a Tasuki application's build (docs/design/apps.md).

    app.py setup BUILD [--app DIRECTORY] [--board BOARD] [--fixture FIXTURE]
                       [--features A,B] [--bootloader] [--profile NAME]
                       [-- MESON-SETUP-ARGUMENTS...]

Reads `target:` from the app's app.io.yaml (DIRECTORY defaults to the current
directory), and for an STM32 board writes BUILD/tasuki-board.ini: the board's
CPU and float-ABI flags as global compile and link arguments, so every
project in the build (the app's own libraries, other subprojects, Tasuki) is
compiled for the board's core. Then runs `meson setup BUILD DIRECTORY` with
Tasuki's toolchain cross file and that one, or reconfigures an existing build.
Meson keeps the flags a build was first configured with, so a board change
deletes BUILD and configures it afresh (pass any -D options again).

--board and --fixture override the description, --features replaces its
feature list (`default` keeps it; features the app's devices imply are added
either way) and --bootloader builds an A/B image. --profile takes both from
meson/profiles/NAME.ini (hil, network, console, storage, full); --features
replaces the profile's list too, so name every feature wanted, and
--bootloader still wins. The script resolves the target as
Tasuki will (tools/target.py), passes the result to Tasuki (-Dtasuki:...), and
writes it to BUILD/tasuki-target.ini as machine-file properties
(tasuki_platform, tasuki_target_board, tasuki_fixture, tasuki_fixture_has,
tasuki_features, tasuki_bootloader), for an app whose own meson.build composes
itself from the features: meson.get_external_property('tasuki_features').
Meson re-reads the file on reconfigure. Further arguments after `--` go to meson
setup, for example `-Dtasuki:probe_serial=...`.

In your own project, run it from Tasuki once Tasuki is in subprojects/:

    meson subprojects download
    python3 subprojects/tasuki/tools/app.py setup build
    meson compile -C build
"""
import argparse
import ast
import configparser
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from tasuki_io import targets  # noqa: E402
from tasuki_io.diagnostics import IoError  # noqa: E402
import target as target_tool  # noqa: E402  (tools/target.py)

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
            f"tasuki_board = '{board.name}'\n")


def profile(name: str) -> tuple[list[str], bool]:
    """Features and bootloader from meson/profiles/NAME.ini."""
    path = ROOT / "meson/profiles" / f"{name}.ini"
    if not path.is_file():
        available = ", ".join(sorted(item.stem for item in path.parent.glob("*.ini")))
        raise SystemExit(f"unknown profile '{name}' (one of: {available})")
    parser = configparser.ConfigParser()
    parser.read(path)
    options = parser["project options"]
    return (ast.literal_eval(options.get("features", "[]")),
            options.get("bootloader", "false").strip() == "true")


def setup(args) -> int:
    if args.profile:
        features, bootloader = profile(args.profile)
        args.features = args.features or ",".join(features)
        args.bootloader = args.bootloader or bootloader
    app = Path(args.app).resolve()
    description = app / "app.io.yaml"
    if not description.is_file():
        raise SystemExit(f"no app.io.yaml in {app}")
    loaded = targets.load()
    request = targets.app_request(description)
    board = args.board or request.board
    resolution = target_tool.app_lines(loaded, argparse.Namespace(
        app=description, board=args.board, fixture=args.fixture,
        features=args.features or "default", bootloader=args.bootloader))
    facts = [line for line in resolution
             if line.split(" ", 1)[0] in ("platform", "board", "fixture", "fixture_has",
                                          "feature")]
    bootloader = args.bootloader or request.bootloader
    features = [line.split(" ", 1)[1] for line in facts if line.startswith("feature ")]
    fixture = next((line.split(" ", 1)[1] for line in facts if line.startswith("fixture ")), "")
    value = {line.split(" ", 1)[0]: line.split(" ", 1)[1] for line in facts
             if line.split(" ", 1)[0] in ("platform", "board")}
    properties = ("# Written by tools/app.py: the resolved target, for the app's meson.build.\n"
                  "[properties]\n"
                  f"tasuki_platform = '{value['platform']}'\n"
                  f"tasuki_target_board = '{value.get('board', '')}'\n"
                  f"tasuki_fixture = '{fixture}'\n"
                  f"tasuki_fixture_has = {quoted([line.split(' ', 1)[1] for line in facts if line.startswith('fixture_has ')])}\n"
                  f"tasuki_features = {quoted(features)}\n"
                  f"tasuki_bootloader = {'true' if bootloader else 'false'}\n")
    build = Path(args.build).resolve()
    existing = (build / "meson-private/coredata.dat").exists()
    command = ["meson", "setup"]
    cross = build / "tasuki-board.ini"
    text = None
    if request.platform == "stm32":
        if board not in loaded.boards:
            raise SystemExit(f"unknown board '{board}' (one of: {', '.join(sorted(loaded.boards))})")
        text = cross_file(board, loaded)
    resolved = build / "tasuki-target.ini"
    if existing and ((text is not None and (not cross.is_file() or cross.read_text() != text))
                     or not resolved.is_file()):
        print(f"board changed: deleting {build} to configure it afresh", flush=True)
        shutil.rmtree(build)
        existing = False
    if existing:
        command.append("--reconfigure")
    command += [str(build), str(app)]
    build.mkdir(parents=True, exist_ok=True)
    resolved.write_text(properties)
    if text is not None:
        cross.write_text(text)
        if not existing:
            command += ["--cross-file", str(TOOLCHAIN), "--cross-file", str(cross),
                        "--cross-file", str(resolved)]
        command.append(f"-Dtasuki:board={board}")
    elif not existing:
        command += ["--native-file", str(resolved)]
    command += [f"-Dtasuki:fixture={fixture}", f"-Dtasuki:features={','.join(features)}",
                f"-Dtasuki:bootloader={'true' if bootloader else 'false'}"]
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
    configure.add_argument("--features", default="",
                           help="comma-separated features replacing the description's (and a "
                                "profile's) list; `default` keeps the description's")
    configure.add_argument("--bootloader", action="store_true",
                           help="build an A/B image with the bootloader")
    configure.add_argument("--profile", default="",
                           help="features and bootloader from meson/profiles/NAME.ini")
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
