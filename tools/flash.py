#!/usr/bin/env python3
"""Program built STM32 ELF images through ST-LINK, or preview the commands."""
import argparse
from pathlib import Path
import shlex
import shutil
import subprocess
import sys


def find_tool(name, override):
    if override:
        candidate = str(Path(override).expanduser())
        found = shutil.which(candidate)
        if found:
            return found
        raise ValueError(f"Cannot execute {candidate}")
    roots = {
        "openocd": ("stmicro/openocd/bin",),
        "STM32_Programmer_CLI": ("stmicro/STM32CubeProgrammer/bin", "STM32CubeProgrammer/bin"),
    }
    for directory in roots[name]:
        found = shutil.which(str(Path.home() / "install" / directory / name))
        if found:
            return found
    found = shutil.which(name)
    if found:
        return found
    raise ValueError(f"Cannot find {name}; set its Meson path option or add it to PATH")


# Linux lists USB devices here; elsewhere the probe checks are skipped.
USB_DEVICES = Path("/sys/bus/usb/devices")


def attached_probes():
    """Serial numbers of the attached ST-LINKs, or None where they cannot be
    listed (no Linux sysfs)."""
    if not USB_DEVICES.is_dir():
        return None
    found = []
    for device in sorted(USB_DEVICES.iterdir()):
        try:
            if (device / "idVendor").read_text().strip() != "0483":
                continue
            if "STLINK" not in (device / "product").read_text().upper().replace("-", ""):
                continue
            found.append((device / "serial").read_text().strip())
        except OSError:
            continue
    return found


def probe_problem(serial, probes):
    """Why programming with `serial` (empty: the first ST-LINK the tool
    finds) could reach the wrong board or none, or None. `probes` is
    attached_probes(). With several ST-LINKs attached, a build without
    probe_serial would program whichever the tool lists first."""
    if probes is None:
        return None
    listed = ", ".join(probes) or "none"
    if serial and serial not in probes:
        return f"no ST-LINK with serial {serial} is attached (attached: {listed})"
    if not serial and len(probes) > 1:
        return (f"{len(probes)} ST-LINKs are attached ({listed}) and the build names none: "
                "choose one with tools/app.py setup BUILD --probe-serial SERIAL")
    return None


def openocd_target(executable, family, serial):
    """OpenOCD's arguments for one board's ST-LINK and chip, before any
    server or programming commands (tools/hil.py starts a server with them)."""
    args = [executable, "-f", "interface/stlink-dap.cfg",
            "-c", "transport select dapdirect_swd"]
    if serial:
        args += ["-c", "adapter serial " + tcl_word(serial)]
    if family == "stm32h7":
        args += ["-c", "set DUAL_BANK 1; set DUAL_CORE 1"]
    return args + ["-f", f"target/{family}x.cfg", "-c", "adapter speed 1800",
                   "-c", "reset_config srst_only srst_nogate connect_assert_srst"]


def tcl_word(value):
    # Quote one Tcl word, including paths with spaces, braces, or substitutions.
    return '"' + ''.join('\\' + c if c in '\\"$[]' else c for c in value) + '"'


def command(backend, executable, family, images, serial, erase_all=False):
    if backend == "cubeprogrammer":
        args = [executable, "-c", "port=SWD", "mode=UR", "reset=HWrst", "ap=0"]
        if serial:
            args.append(f"sn={serial}")
        if erase_all:
            args += ["-e", "all"]
        for image in images:
            args += ["-d", str(image), "-v"]
        return args + ["-rst"]
    args = openocd_target(executable, family, serial) + ["-c", "init; reset halt"]
    if erase_all:
        erase = {"stm32h5": "stm32h5x mass_erase 0",
                 "stm32g0": "stm32g0x mass_erase 0"}.get(family, "flash erase_address 0x08000000 0x200000")
        args += ["-c", erase]
    for image in images:
        args += ["-c", "flash write_image erase " + tcl_word(str(image)),
                 "-c", "verify_image " + tcl_word(str(image))]
    return args + ["-c", "reset run; shutdown"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("cubeprogrammer", "openocd", "plan"), required=True)
    parser.add_argument("--family", choices=("stm32h5", "stm32h7", "stm32g0"), required=True)
    parser.add_argument("--openocd", default="")
    parser.add_argument("--cubeprogrammer", default="")
    parser.add_argument("--serial", default="")
    parser.add_argument("--erase-all", action="store_true",
                        help="Erase all main flash before factory programming (preserves OTP)")
    parser.add_argument("images", nargs="+", type=Path)
    args = parser.parse_args()
    images = [image.resolve() for image in args.images]
    for image in images:
        if not image.is_file():
            parser.error(f"Image does not exist: {image}")
    problem = probe_problem(args.serial, attached_probes())
    if problem and args.backend != "plan":
        parser.error(problem)
    if problem:
        print(f"Note: {problem}", file=sys.stderr)  # a plan still prints
    backends = ("cubeprogrammer", "openocd") if args.backend == "plan" else (args.backend,)
    for backend in backends:
        name = "openocd" if backend == "openocd" else "STM32_Programmer_CLI"
        try:
            executable = find_tool(name, getattr(args, backend))
        except ValueError as error:
            if args.backend != "plan":
                parser.error(str(error))
            print(str(error), file=sys.stderr)
            # Preview is useful on CI and hosts without programming tools too.
            executable = str(Path(getattr(args, backend)).expanduser()) if getattr(args, backend) else name
        invocation = command(backend, executable, args.family, images, args.serial, args.erase_all)
        print(shlex.join(invocation), flush=True)
        if args.backend != "plan":
            subprocess.run(invocation, check=True)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)
