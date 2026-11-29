#!/usr/bin/env python3
"""Bring a hardware-in-the-loop bench up for the HIL suites (docs/guides/testing.md).

    hil.py up CONFIG...       check the bench, then start each board's OpenOCD
    hil.py down CONFIG...     stop the OpenOCD servers `up` started
    hil.py status             attached ST-LINKs, their configurations, servers

CONFIG is a HIL configuration (local/hil/nucleo-h563zi.toml), a board name
(nucleo-h563zi, for local/hil/<board>.toml) or a two-board configuration
(local/hil/pair.toml, meaning both of its boards).

`up` checks, for each board, before starting anything:

- the ARM toolchain on PATH is the one the build was configured with (the
  suite recompiles the build, and Meson finds the compiler on PATH);
- the configuration names a probe_serial, that ST-LINK is attached, and the
  build's probe_serial option is the same;
- the build is configured (its build-config.json exists) for the
  configuration's board, and the GDB the configuration names exists.

It then starts OpenOCD for that ST-LINK on the configuration's gdb_port and
tcl_port (defaults 3333 and 6666; the GDB port is disabled for a board whose
configuration names no gdb, and telnet always is), and waits until the Tcl
port answers. A server already answering on the Tcl port is left alone.
Logs and process IDs go to build/hil/openocd-<board>.{log,pid}.

Run the suites themselves one board at a time (docs/guides/testing.md).
"""
import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
import tomllib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import flash  # noqa: E402  (tools/flash.py)
from tasuki_io import targets  # noqa: E402

LOCAL = ROOT / "local/hil"
OUTPUT = ROOT / "build/hil"
TOOLCHAIN = ROOT / "tools/external/arm-gnu-toolchain-15.2.rel1-x86_64-arm-none-eabi/bin"


class Problem(Exception):
    pass


def configurations(names):
    """(path, configuration) for each board the arguments name."""
    found = []
    for name in names:
        path = Path(name)
        if not path.is_file():
            path = LOCAL / f"{name}.toml"
        if not path.is_file():
            raise Problem(f"no HIL configuration {name} (nor {path.relative_to(ROOT)})")
        config = tomllib.loads(path.read_text())
        if "boards" in config:  # a two-board configuration
            found += configurations(str(ROOT / board) for board in config["boards"].values())
        else:
            found.append((path, config))
    return found


def answers(port):
    try:
        with socket.create_connection(("localhost", port), timeout=1):
            return True
    except OSError:
        return False


def files(board):
    return OUTPUT / f"openocd-{board}.log", OUTPUT / f"openocd-{board}.pid"


def running(pid_file):
    """The process ID `up` recorded, if that process is still alive."""
    try:
        pid = int(pid_file.read_text())
        os.kill(pid, 0)
        return pid
    except (OSError, ValueError):
        return None


def check_toolchain(build):
    compilers = build / "meson-info/intro-compilers.json"
    if not compilers.is_file():
        raise Problem(f"{build} is not configured: set it up with tools/app.py setup "
                      "(docs/guides/testing.md)")
    configured = json.loads(compilers.read_text())["host"]["cpp"]
    found = shutil.which(configured["exelist"][0])
    hint = f'export PATH="{TOOLCHAIN}:$PATH"' if TOOLCHAIN.is_dir() else "put it on PATH"
    if not found:
        raise Problem(f"{configured['exelist'][0]} is not on PATH, and the suite rebuilds "
                      f"{build.name}: {hint}")
    version = subprocess.run([found, "--version"], capture_output=True, text=True,
                             check=False).stdout.splitlines()[:1]
    if version != [configured["full_version"]]:
        raise Problem(f"PATH finds {found} ({version[0] if version else 'unknown'}), but "
                      f"{build.name} was configured with {configured['full_version']}: {hint}")


def check(path, config, probes):
    """The board's family once its bench passes every check, else Problem."""
    name = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
    board = config.get("board", "nucleo-h563zi")
    build = (ROOT / config["build"]).resolve() if "build" in config else None
    if build is None:
        raise Problem(f"{name} names no build")
    check_toolchain(build)
    manifest = build / "build-config.json"
    if not manifest.is_file():
        raise Problem(f"{manifest} is missing: set {build.name} up again with tools/app.py "
                      "setup, which now copies it there")
    built = json.loads(manifest.read_text())
    if built["board"] != board:
        raise Problem(f"{build.name} is built for {built['board']}, but {name} is for {board}")
    serial = config.get("probe_serial", "")
    if not serial:
        raise Problem(f"{name} names no probe_serial (attached ST-LINKs: "
                      f"{', '.join(probes or []) or 'none'})")
    problem = flash.probe_problem(serial, probes)
    if problem:
        raise Problem(f"{name}: {problem}")
    options = {item["name"]: item["value"] for item in json.loads(
        (build / "meson-info/intro-buildoptions.json").read_text())}
    if options.get("tasuki:probe_serial") != serial:
        raise Problem(f"{build.name} programs probe "
                      f"'{options.get('tasuki:probe_serial', '')}', not {name}'s {serial}: "
                      f"tools/app.py setup {config['build']} ... --probe-serial {serial}")
    if "gdb" in config and not (ROOT / config["gdb"]).is_file() and not shutil.which(config["gdb"]):
        raise Problem(f"{name}: GDB {config['gdb']} does not exist")
    for key in ("uart",):
        if key in config and not Path(config[key]).exists():
            raise Problem(f"{name}: {key} device {config[key]} does not exist")
    loaded = targets.load_for(built.get("board_directory") or None)
    return loaded.chips[loaded.boards[board].chip].family, options.get("tasuki:openocd", "")


def up(names):
    probes = flash.attached_probes()
    boards = configurations(names)
    plans = []
    for path, config in boards:  # check every board before starting any
        family, openocd = check(path, config, probes)
        plans.append((config, family, config.get("openocd") or openocd))
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for config, family, openocd in plans:
        board = config.get("board", "nucleo-h563zi")
        tcl = config.get("tcl_port", 6666)
        if answers(tcl):
            print(f"{board}: OpenOCD already answers on Tcl port {tcl}; left as it is")
            continue
        gdb = f"gdb_port {config.get('gdb_port', 3333)}" if "gdb" in config else "gdb_port disabled"
        command = flash.openocd_target(flash.find_tool("openocd", openocd), family,
                                       config["probe_serial"])
        command += ["-c", gdb, "-c", f"tcl_port {tcl}", "-c", "telnet_port disabled"]
        log, pid_file = files(board)
        with log.open("w") as output:
            process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT,
                                       stdin=subprocess.DEVNULL, start_new_session=True)
        pid_file.write_text(f"{process.pid}\n")
        deadline = time.monotonic() + 15
        while not answers(tcl):
            if process.poll() is not None or time.monotonic() > deadline:
                process.kill()
                pid_file.unlink(missing_ok=True)
                tail = "".join(log.read_text().splitlines(keepends=True)[-15:])
                raise Problem(f"{board}: OpenOCD did not start ({shlex.join(command)}):\n{tail}")
            time.sleep(0.2)
        print(f"{board}: OpenOCD for {config['probe_serial']} on Tcl port {tcl}, {gdb} "
              f"(pid {process.pid}, log {log.relative_to(ROOT)})")


def down(names):
    for _path, config in configurations(names):
        board = config.get("board", "nucleo-h563zi")
        _log, pid_file = files(board)
        pid = running(pid_file)
        if pid:
            os.kill(pid, signal.SIGTERM)
            print(f"{board}: stopped OpenOCD (pid {pid})")
        elif answers(config.get("tcl_port", 6666)):
            print(f"{board}: the OpenOCD on Tcl port {config.get('tcl_port', 6666)} was not "
                  "started by hil.py; stop it yourself")
        else:
            print(f"{board}: no OpenOCD running")
        pid_file.unlink(missing_ok=True)


def status(_names):
    probes = flash.attached_probes()
    known = {}
    for path in sorted(LOCAL.glob("*.toml")) if LOCAL.is_dir() else []:
        config = tomllib.loads(path.read_text())
        if "probe_serial" in config:
            known.setdefault(config["probe_serial"], []).append((path, config))
    if probes is None:
        print("ST-LINKs cannot be listed on this host")
        probes = []
    for serial in probes:
        entries = known.get(serial, [])
        print(f"ST-LINK {serial}: "
              + (", ".join(str(path.relative_to(ROOT)) for path, _ in entries)
                 or "no local/hil configuration names it"))
        for path, config in entries[:1]:
            tcl = config.get("tcl_port", 6666)
            pid = running(files(config.get("board", "nucleo-h563zi"))[1])
            state = (f"started by hil.py (pid {pid})" if pid else "running") if answers(tcl) \
                else "not running"
            print(f"  OpenOCD on Tcl port {tcl}: {state}")
    for serial in sorted(set(known) - set(probes)):
        print(f"not attached: {serial} ("
              + ", ".join(str(path.relative_to(ROOT)) for path, _ in known[serial]) + ")")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help in (("up", "check the bench and start OpenOCD"),
                       ("down", "stop the OpenOCD servers up started")):
        command = commands.add_parser(name, help=help)
        command.add_argument("configs", nargs="+", metavar="CONFIG")
    commands.add_parser("status", help="attached ST-LINKs and their OpenOCD servers")
    args = parser.parse_args(argv)
    try:
        {"up": up, "down": down, "status": status}[args.command](getattr(args, "configs", []))
    except (Problem, ValueError) as problem:
        print(f"hil.py: {problem}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
