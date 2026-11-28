#!/usr/bin/env python3
"""Project-local format and lint entry points; all caches stay under build/."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
GENERATED = ("third_party",)
# ST-generated board code (CubeMX Core/, Drivers/ and the H755's Common/)
# under any board directory, so a new board needs no edit here.
GENERATED_BOARD_DIRS = ("Core", "Drivers", "Common")


def generated_dirs() -> list[str]:
    """Repository-relative generated directories, for cppcheck's -i."""
    boards = ROOT / "platform/stm32/boards"
    found = [str(path.relative_to(ROOT)) for path in boards.glob("*/**/")
             if path.name in GENERATED_BOARD_DIRS
             and not any(part in GENERATED_BOARD_DIRS
                         for part in path.relative_to(boards).parts[:-1])]
    return list(GENERATED) + sorted(found)


def generated(path: Path) -> bool:
    if any(path.is_relative_to(ROOT / folder) for folder in GENERATED):
        return True
    boards = ROOT / "platform/stm32/boards"
    return path.is_relative_to(boards) and any(
        part in GENERATED_BOARD_DIRS for part in path.relative_to(boards).parts[:-1])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("check", choices=("format", "format-check", "lint"))
    args = parser.parse_args()
    sources = sorted(
        str(path) for directory in ("lib", "apps", "platform", "examples", "tests")
        for path in (ROOT / directory).rglob("*") if path.suffix in (".h", ".hpp", ".c", ".cpp")
        and not generated(path)
    )
    if args.check.startswith("format"):
        executable = shutil.which("clang-format-15") or shutil.which("clang-format")
        if not executable:
            sys.exit("Install clang-format (version 15 recommended).")
        options = ["-i"] if args.check == "format" else ["--dry-run", "--Werror"]
        subprocess.run([executable, "--style=file", *options, *sources], cwd=ROOT, check=True)
    else:
        executable = shutil.which("cppcheck")
        if not executable:
            sys.exit("Install cppcheck to run lint.")
        cache = ROOT / "build" / "cppcheck"
        cache.mkdir(parents=True, exist_ok=True)
        command = [
            executable, "--std=c++20", "--enable=warning,performance,portability",
            "--error-exitcode=1", "--inline-suppr", "--template=gcc",
            # CRTP deliberately replaces inherited defaults without virtual methods.
            "--suppress=duplInheritedMember",
            *[f"-i{folder}" for folder in generated_dirs()],
            f"--cppcheck-build-dir={cache}", "-I.", "-Ilib",
        ]
        subprocess.run(command + [name for name in
            ("lib", "apps", "platform", "examples")
            if (ROOT / name).is_dir()], cwd=ROOT, check=True)
        # Directory traversal omits unreferenced header-only components. Check
        # HAL headers explicitly, including C++ code using the .h convention.
        hal_headers = sorted(str(path) for path in (ROOT / "lib/hal").rglob("*")
                             if path.suffix in (".h", ".hpp"))
        hal_headers += [str(path) for path in (ROOT / "lib/drivers").rglob("*")
                        if path.suffix in (".h", ".hpp")]
        hal_headers += [str(path) for path in (ROOT / "lib/io").rglob("*")
                        if path.suffix in (".h", ".hpp")]
        hal_headers += [str(ROOT / name) for name in (
            "platform/fake/bus.hpp", "platform/stm32/bus/driver.h",
            "platform/stm32/bus/i2c_controller.hpp",
            "platform/stm32/bus/spi_dma.h", "platform/stm32/families/stm32h7/spi_dma.h",
            "platform/stm32/families/stm32h5/spi_dma.h",
            "lib/storage/module.hpp", "lib/storage/read_file.h", "lib/update/file.h", "lib/storage/sd/initializer.h", "lib/storage/sd/read.h", "lib/storage/sd/transport.h",
            "lib/storage/sd/session.h", "lib/watchdog/health.hpp",
            "lib/net/file_transfer.hpp")]
        subprocess.run(command + ["--language=c++", *hal_headers], cwd=ROOT, check=True)



if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)
