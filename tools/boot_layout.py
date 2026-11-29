#!/usr/bin/env python3
"""Emit a board's A/B layout and check the final bootloader code-size limit.

The layout follows from the board's chip flash geometry and its bootloader
policy (targets/, docs/spec/targets.md "Flash layouts")."""
import argparse
import json
from pathlib import Path
import re
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tasuki_io import targets  # noqa: E402


def flash_size(path, base, bank_size):
    data = Path(path).read_bytes()
    if data[:6] != b"\x7fELF\x01\x01":
        raise ValueError("expected little-endian ELF32")
    phoff = struct.unpack_from("<I", data, 28)[0]
    entsize, count = struct.unpack_from("<HH", data, 42)
    end = base
    for i in range(count):
        kind, _, _, physical, size, _, _, _ = struct.unpack_from("<8I", data, phoff + i * entsize)
        if kind == 1 and size and base <= physical < base + bank_size:
            end = max(end, physical + size)
    if end == base:
        raise ValueError("no flash load segments")
    return end - base


def linker(source, origin, length):
    output, count = re.subn(r"(FLASH\s*\(rx\)\s*:\s*)ORIGIN\s*=\s*0x[0-9a-fA-F]+,\s*LENGTH\s*=\s*\w+",
        rf"\g<1>ORIGIN = 0x{origin:08x}, LENGTH = {length}", source)
    if count != 1:
        raise ValueError("expected one FLASH memory definition")
    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe", type=Path)
    parser.add_argument("--board", required=True,
                        help="a board name (platform/*/boards/<board>/) or an app's board directory")
    parser.add_argument("--source-linker", type=Path, required=True)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    loaded = targets.load_for(args.board)
    name = targets.board_name(args.board)
    if name not in loaded.boards:
        parser.error(f"unknown board '{args.board}'")
    board = loaded.boards[name]
    if board.bootloader is None:
        parser.error(f"{board.name} has no bootloader policy")
    chip = loaded.chips[board.chip]
    plan = targets.boot_layout(chip, board.bootloader)
    base, bank = chip.flash.base, plan["bank_size"]
    size = flash_size(args.probe, base, bank) if args.probe else None
    reserve = plan["boot_reservation"]
    if size is not None and size > reserve:
        parser.error(f"bootloader probe ({size}) exceeds fixed reservation ({reserve})")
    if args.check:
        actual = flash_size(args.check, base, bank)
        if actual > reserve:
            parser.error(f"final bootloader ({actual}) exceeds fixed reservation ({reserve})")
        print(f"Bootloader {actual} bytes; reservation {reserve} bytes (code-size limit)")
        return
    directory = args.directory
    directory.mkdir(parents=True, exist_ok=True)
    sector, prefix = plan["sector_size"], plan["boot_erase_reservation"]
    slots, metadata = plan["slots"], plan["metadata"]
    layout = {"boot_size": size, "boot_reservation": reserve, "boot_erase_reservation": prefix,
              "slot_size": plan["slot_size"], "slots": slots, "metadata": metadata,
              "sector_size": sector, "write_size": plan["write_size"],
              "product": plan["product"], "revision": plan["revision"],
              "otp_emulator_base": plan["otp_emulator_base"],
              "otp_emulator_size": plan["otp_emulator_size"],
              # The chip's geometry, for tools/factory.py's checks.
              "flash_base": base, "bank_size": bank,
              "ram_base": chip.ram[0].base, "ram_end": chip.ram[0].base + chip.ram[0].size}
    if plan["second_core_address"] is not None:
        layout["m4_address"] = plan["second_core_address"]
        layout["m4_reservation"] = plan["second_core_reservation"]
    (directory / "layout.json").write_text(json.dumps(layout, indent=2) + "\n")
    header = ("#pragma once\n#include \"boot/flash.h\"\nnamespace tasuki::boot {\n"
              "inline constexpr Layout kLayout{{"
              + ",".join(hex(x) for x in slots) + "},{"
              + ",".join(hex(x) for x in metadata)
              + f"}}, {layout['slot_size']}, {sector}, {layout['write_size']}, "
              + f"{layout['product']}, {layout['revision']}, {plan['operation_timeout_us']}}};\n")
    if plan["otp_emulator_size"]:
        otp_base, otp_size = plan["otp_emulator_base"], plan["otp_emulator_size"]
        header += (f"inline constexpr std::uint32_t kOtpEmulatorBase = {otp_base:#x};\n"
                   f"inline constexpr std::uint32_t kOtpEmulatorSize = {otp_size};\n"
                   f"static_assert(kOtpEmulatorBase % {sector} == 0);\n"
                   "static_assert(kOtpEmulatorBase + kOtpEmulatorSize <= kLayout.metadata[1]);\n")
    header += "}\n"
    (directory / "layout.h").write_text(header)
    source = args.source_linker.read_text()
    (directory / "boot.ld").write_text(linker(source, base, reserve))
    for name, origin in zip(("slot_a.ld", "slot_b.ld"), slots):
        (directory / name).write_text(linker(source, origin, layout["slot_size"]))
    print(f"Bootloader limit {reserve}; erase reservation {prefix}; each app {layout['slot_size']}")


if __name__ == "__main__":
    main()
