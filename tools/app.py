#!/usr/bin/env python3
"""Create or configure a Tasuki application (docs/spec/apps.md).

    app.py new DIRECTORY [--example counter|blinky|storage]
    app.py setup BUILD [--app DIRECTORY | --app DESCRIPTION.io.yaml]
                       [--board BOARD] [--fixture FIXTURE] [--features A,B]
                       [--bootloader] [--probe-serial SERIAL]
                       [--logging | --no-logging] [--openocd PATH]
                       [--cubeprogrammer PATH] [--version-build N]
                       [-- MESON-SETUP-ARGUMENTS...]

Reads `target:` from the app's description: DIRECTORY/app.io.yaml (DIRECTORY
defaults to the current directory), or a variant description beside it
(such as examples/stm32_console/hil.io.yaml). Prints each resolved feature
and where it came from. For an STM32 board it writes BUILD/tasuki-board.ini: the board's
CPU and float-ABI flags as global compile and link arguments, so every
project in the build (the app's own libraries, other subprojects, Tasuki) is
compiled for the board's core. Then runs `meson setup BUILD DIRECTORY` with
Tasuki's toolchain cross file and that one, or reconfigures an existing build.
Meson keeps the flags a build was first configured with, so a board change
deletes BUILD and configures it afresh (pass any -D options again).

--board and --fixture override the description, --features adds features to
the description's (nothing removes one: to build less, change the
description or choose a variant), and --bootloader builds an A/B image
(docs/spec/apps.md#feature-resolution). The script resolves the target as
Tasuki will (tools/target.py), passes the result to Tasuki (-Dtasuki:...), and
writes it to BUILD/tasuki-target.ini as machine-file properties
(tasuki_platform, tasuki_target_board, tasuki_fixture, tasuki_fixture_has,
tasuki_features, tasuki_bootloader, tasuki_description), for an app whose own meson.build composes
itself from the features: meson.get_external_property('tasuki_features').
Meson re-reads the file on reconfigure.

--probe-serial, --logging/--no-logging, --openocd, --cubeprogrammer and
--version-build set Tasuki's options of the same names (-Dtasuki:...); like
any Meson option they persist across reconfigures until set again, and a
reconfigure lists each Tasuki option it keeps at a value other than its
default. Further arguments after `--` go to meson setup, for any other option.

In your own project, run it from Tasuki once Tasuki is in subprojects/:

    meson subprojects download
    python3 subprojects/tasuki/tools/app.py setup build
    meson compile -C build
"""
import argparse
import ast
import json
from pathlib import Path
import re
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
# Tasuki options set by flags of the same name (dashes for underscores).
TASUKI_OPTIONS = ("probe_serial", "logging", "openocd", "cubeprogrammer", "version_build")
# Tasuki options every setup sets (from the description and the flags above
# it), or the app's own project sets: never stale.
ALWAYS_SET = ("board", "platform", "app_name", "app_description", "app_dependencies",
              "fixture", "features", "bootloader")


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


def option_defaults() -> dict:
    """Each Tasuki option's default value, from meson.options."""
    defaults = {}
    text = (ROOT / "meson.options").read_text()
    for chunk in re.split(r"^option\(", text, flags=re.M)[1:]:
        name = re.match(r"\s*'(\w+)'", chunk)
        value = re.search(r"\bvalue:\s*('(?:[^'\\]|\\.)*'|true|false|-?\d+|\[[^\]]*\])", chunk)
        if name and value:
            literal = value.group(1).replace("true", "True").replace("false", "False")
            defaults[name.group(1)] = ast.literal_eval(literal)
    return defaults


def kept_options(build: Path, args) -> list[str]:
    """Tasuki options an earlier configure set, which this one keeps without
    naming them: Meson options persist, so a stale --probe-serial would
    otherwise go unnoticed."""
    path = build / "meson-info/intro-buildoptions.json"
    if not path.is_file():
        return []
    named = {name for name in TASUKI_OPTIONS if getattr(args, name) is not None}
    named |= {match.group(1) for argument in args.meson
              for match in [re.match(r"(?:-D)?tasuki:(\w+)=", argument)] if match}
    defaults = option_defaults()
    kept = []
    for option in json.loads(path.read_text()):
        name = option["name"].removeprefix("tasuki:")
        if (option["name"].startswith("tasuki:") and name not in ALWAYS_SET
                and name not in named and name in defaults
                and option["value"] != defaults[name]):
            value = option["value"]
            if name == "logging":  # the default is on
                kept.append("--no-logging")
            elif name in TASUKI_OPTIONS:
                kept.append(f"--{name.replace('_', '-')} {value}")
            else:
                text = str(value).lower() if isinstance(value, bool) else value
                kept.append(f"-Dtasuki:{name}={text}")
    return kept


def description_of(path: Path) -> tuple[Path, Path]:
    """The app's project directory and description: a directory's
    app.io.yaml, or a variant description file in the app's directory."""
    path = path.resolve()
    if path.is_file():
        if not path.name.endswith(".io.yaml"):
            raise SystemExit(f"{path} is not an IO description (*.io.yaml)")
        app, description = path.parent, path
    else:
        app, description = path, path / "app.io.yaml"
    if not description.is_file():
        raise SystemExit(f"no app.io.yaml in {app}")
    if not (app / "meson.build").is_file():
        raise SystemExit(f"{app} has no meson.build: --app names the app's directory "
                         "or a description in it")
    return app, description


def new_project(args) -> int:
    """Keep the starter sources and their framework pin at the same revision."""
    directory = Path(args.directory).absolute()
    name = directory.name
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', name):
        raise SystemExit("use a project name starting with a letter or digit, with only "
                         "letters, digits, dots, underscores or hyphens")
    git = ['git', '-C', str(ROOT)]
    revision = subprocess.check_output([*git, 'rev-parse', 'HEAD'], text=True).strip()
    try:
        directory.mkdir(parents=True)
    except FileExistsError:
        raise SystemExit(f'{directory} already exists; choose a new directory') from None
    try:
        subprojects = directory / 'subprojects'
        subprojects.mkdir()
        checkout = subprojects / 'tasuki'
        url = 'https://github.com/djacobow/tasuki.git'
        # Materialize the exact pin from the local checkout. A fresh project
        # works offline, including for a developer trying an unpublished HEAD.
        subprocess.run(['git', 'init', '--quiet', str(checkout)], check=True)
        git = ['git', '-C', str(checkout)]
        subprocess.run([*git, 'fetch', '--quiet', '--depth=1', ROOT.as_uri(), revision], check=True)
        subprocess.run([*git, 'checkout', '--quiet', '--detach', revision], check=True)
        subprocess.run([*git, 'remote', 'add', 'origin', url], check=True)
        source = checkout / 'examples' / args.example
        shutil.copytree(source, directory, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('subprojects', 'README.md'))
        # Drop the example's repository-only command comments and change its
        # Meson project name. app_name follows meson.project_name().
        meson = directory / 'meson.build'
        text = meson.read_text()
        match = re.search(rf"^project\('{args.example}',", text, re.MULTILINE)
        if not match:
            raise ValueError(f"{source}/meson.build has no project named {args.example}")
        meson.write_text(f"project('{name}'," + text[match.end():])
        (directory / '.gitignore').write_text('/build/\n/subprojects/tasuki/\n/subprojects/.wraplock\n')
        (subprojects / 'tasuki.wrap').write_text(
            f'[wrap-git]\nurl = {url}\nrevision = {revision}\ndepth = 1\n')
    except (OSError, ValueError, subprocess.CalledProcessError):
        shutil.rmtree(directory)
        raise

    print(f'Created {name} from {args.example} at {revision}.\n'
          f'  cd {shlex.quote(str(directory))}')
    if args.example != 'counter':
        extra = ' third_party/fatfs' if args.example == 'storage' else ''
        print('  # Vendor packages for the default NUCLEO-H563ZI:')
        print('  git -C subprojects/tasuki submodule update --init third_party/STM32CubeH5' + extra)
        print('  git -C subprojects/tasuki/third_party/STM32CubeH5 submodule update --init '
              'Drivers/CMSIS/Device/ST/STM32H5xx Drivers/STM32H5xx_HAL_Driver')
    print('  python3 subprojects/tasuki/tools/app.py setup build\n'
          '  meson compile -C build')
    print('  meson test -C build' if args.example == 'counter' else
          '  meson compile -C build flash-plan')
    if not published(revision):
        sys.stdout.flush()
        print(f'warning: {revision[:12]} is on none of this checkout\'s remote branches. '
              f'This project builds here, but a fresh clone of it fetches the pin '
              f'from {url}: push the commit before sharing the project.', file=sys.stderr)
    return 0


def published(revision: str, root: Path = ROOT) -> bool:
    """Whether a remote-tracking branch of the checkout (as last fetched)
    contains the revision."""
    found = subprocess.run(['git', '-C', str(root), 'branch', '--remotes', '--contains', revision],
                           capture_output=True, text=True)
    return found.returncode == 0 and bool(found.stdout.strip())


def board_properties(app: Path, board, resolution: list[str]) -> str:
    """For an app's own board: its code, which the app's meson.build hands to
    Tasuki as dependencies (Meson's sandbox keeps Tasuki from compiling the
    app's files), with paths relative to the app's directory
    (docs/spec/apps.md#an-apps-own-board)."""
    directory = Path(board.directory)
    if not directory.is_relative_to(app):
        raise SystemExit(f"board directory {directory} is outside the app's directory {app}: "
                         "an app's own board lives in the app's source tree")

    def values(key: str) -> list[str]:
        return [line.split(" ", 1)[1] for line in resolution if line.startswith(key + " ")]

    def relative(paths: list[str]) -> list[str]:
        return [str((directory / path).relative_to(app)) for path in paths]

    system = values("board_system_source")
    boot = values("board_startup") + system
    return (f"tasuki_board_directory = '{directory.relative_to(app)}'\n"
            f"tasuki_board_firmware_sources = {quoted(relative(values('board_sources') + system))}\n"
            f"tasuki_board_boot_sources = {quoted(relative(boot))}\n"
            f"tasuki_board_includes = {quoted(relative(values('board_includes')))}\n")


def setup(args) -> int:
    app, description = description_of(Path(args.app))
    request = targets.app_request(description)
    # A board given as a path is an app's own board directory: --board's is
    # relative to the current directory, the description's to the description.
    if args.board and targets.is_board_path(args.board):
        args.board = str(Path(args.board).resolve())
    own = args.board if args.board and targets.is_board_path(args.board) else (
        None if args.board else request.board_directory)
    loaded = targets.load_for(own)
    board = targets.board_name(args.board) if args.board else request.board
    resolution = target_tool.app_lines(loaded, argparse.Namespace(
        app=description, board=args.board, fixture=args.fixture,
        features=args.features, bootloader=args.bootloader))
    facts = [line for line in resolution
             if line.split(" ", 1)[0] in ("platform", "board", "fixture", "fixture_has",
                                          "feature", "feature_source")]
    sources = dict(line.split(" ", 2)[1:] for line in facts
                   if line.startswith("feature_source "))
    bootloader = args.bootloader or request.bootloader
    features = [line.split(" ", 1)[1] for line in facts if line.startswith("feature ")]
    width = max((len(name) for name in features), default=0)
    print(f"Features for {description.relative_to(app.parent)}:" if features else
          "Features: none", flush=True)
    for name in features:
        print(f"  {name:<{width}}  {sources.get(name, '')}", flush=True)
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
                  f"tasuki_description = '{description}'\n"
                  f"tasuki_bootloader = {'true' if bootloader else 'false'}\n")
    if board and board in loaded.boards and not loaded.boards[board].in_tasuki:
        properties += board_properties(app.resolve(), loaded.boards[board], resolution)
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
        kept = kept_options(build, args)
        if kept:
            print("Kept from an earlier setup (give a new value to change it): "
                  + ", ".join(kept), flush=True)
    command += [str(build), str(app)]
    build.mkdir(parents=True, exist_ok=True)
    resolved.write_text(properties)
    if text is not None:
        cross.write_text(text)
        if not existing:
            command += ["--cross-file", str(TOOLCHAIN), "--cross-file", str(cross),
                        "--cross-file", str(resolved)]
        # An app's own board goes to Tasuki as its directory.
        command.append(f"-Dtasuki:board={own or board}")
    elif not existing:
        command += ["--native-file", str(resolved)]
    # Only the added features: Tasuki resolves the rest from the description,
    # so each feature's source stays what the description says.
    added = [name for name in args.features.split(",") if name]
    command += [f"-Dtasuki:app_description={description}",
                f"-Dtasuki:fixture={fixture}", f"-Dtasuki:features={','.join(added)}",
                f"-Dtasuki:bootloader={'true' if bootloader else 'false'}"]
    for name in TASUKI_OPTIONS:
        value = getattr(args, name)
        if value is not None:
            if isinstance(value, bool):
                value = "true" if value else "false"
            command.append(f"-Dtasuki:{name}={value}")
    command += args.meson
    print(shlex.join(command), flush=True)
    return subprocess.run(command, check=False).returncode


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("new", help="create a standalone project from a tested example")
    create.add_argument("directory", help="new directory; its last component names the project")
    create.add_argument("--example", choices=("counter", "blinky", "storage"), default="counter")
    configure = commands.add_parser("setup", help="configure (or reconfigure) an app's build")
    configure.add_argument("build")
    configure.add_argument("--app", default=".",
                           help="the app's directory (default: .), or a variant description "
                                "in it (DIRECTORY/NAME.io.yaml)")
    configure.add_argument("--board", default="", help="override the description's board")
    configure.add_argument("--fixture", default="", help="override the description's fixture")
    configure.add_argument("--features", default="",
                           help="comma-separated features to add to the description's")
    configure.add_argument("--bootloader", action="store_true",
                           help="build an A/B image with the bootloader")
    configure.add_argument("--probe-serial", help="ST-LINK serial for flash and flash-openocd")
    logging = configure.add_mutually_exclusive_group()
    logging.add_argument("--logging", dest="logging", action="store_true", default=None,
                         help="build with logging (the default)")
    logging.add_argument("--no-logging", dest="logging", action="store_false",
                         help="build without logging")
    configure.add_argument("--openocd", help="OpenOCD executable for flash-openocd")
    configure.add_argument("--cubeprogrammer",
                           help="STM32_Programmer_CLI executable for flash")
    configure.add_argument("--version-build", help="CI build number stamped into the images")
    argv = list(sys.argv[1:] if argv is None else argv)
    split = argv.index("--") if argv[:1] == ["setup"] and "--" in argv else len(argv)
    args = parser.parse_args(argv[:split])
    if args.command == 'new':
        return new_project(args)
    args.meson = argv[split + 1:]
    try:
        return setup(args)
    except IoError as problem:
        print(problem, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
