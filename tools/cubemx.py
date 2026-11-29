#!/usr/bin/env python3
"""Configure and regenerate a board's CubeMX code headlessly (STM32CubeMX).

    cubemx.py configure <board>   replay <board directory>/cubemx.txt into
                                  <board directory>/<board>.ioc
    cubemx.py generate <board> [--user-code-from <board directory>]
                                  regenerate <board directory>/Core from the .ioc

Generation runs in a scratch copy: the board's .ioc and Core/ are copied
there, CubeMX regenerates in place (keeping the code between USER CODE
markers), and only Core/Inc and Core/Src come back. A dual-core board has one
Core/ per core (CM7/Core, CM4/Core); each is handled the same way, and the
shared Common/ directory is not taken from CubeMX. The startup file, linker
scripts and CMake files in the board directory carry Tasuki changes and are
never overwritten; CubeMX's copies stay in the scratch directory. Files come
back with LF line endings, so regenerating an unchanged .ioc changes nothing.

<board> is a Tasuki board's name or an app's board directory (a path, as
in an app's `target.board`).

--user-code-from copies USER CODE blocks from another board's Core/ (same
file names, same block names, except each file's Header), which is how a new
board starts with Tasuki's hooks. Use it once, when creating a board's Core/;
later regenerations keep the board's own USER CODE.

STM32CubeMX resolves a relative script path against its own directory, so
scripts are always passed by absolute path; without one it opens its GUI.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from tasuki_io import targets  # noqa: E402

CUBEMX = Path(os.environ.get("CUBEMX",
                             Path.home() / "install/stmicro/STM32CubeMX/STM32CubeMX"))
# Generated source directories: single-core boards, then each core of a
# dual-core part.
CORE_DIRECTORIES = ("Core", "CM7/Core", "CM4/Core")
BLOCK = re.compile(r"(/\* USER CODE BEGIN (.+?) \*/\n)(.*?)(^[ \t]*/\* USER CODE END \2 \*/)",
                   re.S | re.M)


def run(lines: list[str], scratch: Path) -> None:
    """Run a CubeMX script; every command must succeed."""
    script = scratch / "cubemx-script.txt"
    script.write_text("\n".join(lines + ["exit"]) + "\n")
    result = subprocess.run([str(CUBEMX), "-sj", str(script.resolve())], capture_output=True,
                            text=True, timeout=600)
    answers = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
    failed = [(a.get("command"), (a.get("error") or {}).get("message", ""))
              for a in answers if a.get("result") != "success"]
    if failed or not answers:
        raise SystemExit(f"CubeMX script failed: {failed or result.stdout[-2000:]}")


def board_directory(board: str) -> tuple[str, Path]:
    """The board's name and directory: a Tasuki board's name, or an app's
    board directory (a path)."""
    loaded = targets.load_for(board)
    name = targets.board_name(board)
    if name not in loaded.boards:
        raise SystemExit(f"unknown board '{board}'")
    return name, ROOT / loaded.boards[name].directory


def shown(path: Path) -> Path:
    return path.relative_to(ROOT) if path.is_relative_to(ROOT) else path


def configure(board: str) -> None:
    name, directory = board_directory(board)
    source = directory / "cubemx.txt"
    if not source.is_file():
        raise SystemExit(f"no CubeMX script {source}")
    lines = [line.strip() for line in source.read_text().splitlines()
             if line.strip() and not line.lstrip().startswith("#")]
    with tempfile.TemporaryDirectory() as temporary:
        scratch = Path(temporary)
        run(lines + ["SetStructure Advanced", 'SetCopyLibrary "copy as reference"',
                     f"project path {scratch}", f"config saveas {scratch / (name + '.ioc')}"],
            scratch)
        shutil.copy(scratch / name / f"{name}.ioc", directory / f"{name}.ioc")
    print(f"wrote {shown(directory / (name + '.ioc'))}")


def transplant(target: Path, donor: Path) -> int:
    """Give every USER CODE block the donor also has the donor's content."""
    donated = {m.group(2): m.group(3) for m in BLOCK.finditer(donor.read_text())
               if m.group(3).strip() and m.group(2) != "Header"}
    count = 0

    def fill(match: re.Match) -> str:
        nonlocal count
        if match.group(2) not in donated or match.group(3) == donated[match.group(2)]:
            return match.group(0)
        count += 1
        return match.group(1) + donated[match.group(2)] + match.group(4)

    target.write_text(BLOCK.sub(fill, target.read_text()))
    return count


def generate(board: str, donor: Path | None) -> None:
    name, directory = board_directory(board)
    ioc = directory / f"{name}.ioc"
    if not ioc.is_file():
        raise SystemExit(f"no {shown(ioc)}; run `cubemx.py configure {name}` first")
    with tempfile.TemporaryDirectory() as temporary:
        project = Path(temporary) / name
        project.mkdir()
        shutil.copy(ioc, project / ioc.name)
        for core in CORE_DIRECTORIES:
            if (directory / core).is_dir():
                shutil.copytree(directory / core, project / core)
        run([f"config load {project / ioc.name}", "project generate noFirmwareDownload"],
            Path(temporary))
        cores = [core for core in CORE_DIRECTORIES if (project / core).is_dir()]
        if not cores:
            raise SystemExit("CubeMX generated no Core directory")
        for core in cores:
            for folder in ("Inc", "Src"):
                for path in sorted((project / core / folder).iterdir()):
                    destination = directory / core / folder / path.name
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    # CubeMX writes some files with CRLF when regenerating
                    # over them; keep LF so an unchanged regeneration is a no-op.
                    destination.write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))
                    source = donor / core / folder / path.name if donor is not None else None
                    if source is not None and source.is_file():
                        filled = transplant(destination, source)
                        if filled:
                            print(f"{shown(destination)}: {filled} USER CODE blocks "
                                  f"from {shown(donor)}")
        print("regenerated " + ", ".join(str(shown(directory / core))
                                         for core in cores))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("configure").add_argument("board")
    generated = commands.add_parser("generate")
    generated.add_argument("board")
    generated.add_argument("--user-code-from", type=Path)
    args = parser.parse_args()
    if not CUBEMX.exists():
        raise SystemExit(f"STM32CubeMX not found at {CUBEMX}; set CUBEMX")
    if args.command == "configure":
        configure(args.board)
    else:
        donor = (ROOT / args.user_code_from).resolve() if args.user_code_from else None
        generate(args.board, donor)
    return 0


if __name__ == "__main__":
    sys.exit(main())
