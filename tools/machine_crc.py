"""Seal the CRC table in an ARM ELF32 application, preserving load addresses."""
import argparse
from pathlib import Path
import struct
import subprocess
import zlib


def crc_table(payload, block):
    return b"".join(struct.pack("<I", zlib.crc32(payload[i:i + block]))
                    for i in range(0, len(payload), block))


def prepare(image, base, table, block, tables):
    """Patch in place. Read the programmed bytes at their physical addresses.
    Expose linker alignment padding inside LOAD segments to section-based
    programmers as well (GDB, objcopy -O ihex). Skip all NOLOAD storage."""
    if image[:6] != b"\x7fELF\x01\x01" or block <= 0 or table <= base:
        raise ValueError("expected a little-endian ELF32 application")
    phoff, shoff = struct.unpack_from("<II", image, 28)
    phsize, phnum, shsize, shnum = struct.unpack_from("<4H", image, 42)
    sections = []
    for i in range(shnum):
        header = shoff + i * shsize
        _, kind, flags, vma, offset, size = struct.unpack_from("<6I", image, header)
        if flags & 2 and kind != 8 and size:  # SHF_ALLOC, file-backed
            sections.append((offset, size, vma, header))
    loads = []
    for i in range(phnum):
        kind, off, vma, physical, size = struct.unpack_from("<5I", image, phoff + i * phsize)
        if kind == 1 and size:
            loads.append((physical, off, vma, size))
    payload = bytearray()
    entries = None
    for physical, off, vma, size in sorted(loads):
        if physical != base + len(payload) or entries is not None:
            raise ValueError("expected contiguous flash loads ending in the CRC table")
        # Expose padding already present in this segment's file and memory.
        members = sorted((pos, header) for pos, length, addr, header in sections
                         if off <= pos and pos + length <= off + size and addr - vma == pos - off)
        if not members or members[0][0] != off:
            raise ValueError("expected a loadable section at the segment start")
        for (pos, header), end in zip(members, [p for p, _ in members[1:]] + [off + size]):
            struct.pack_into("<I", image, header + 20, end - pos)
        if physical <= table < physical + size:
            start = off + table - physical
            payload.extend(image[off:start])
            entries = crc_table(payload, block)
            if start + tables * len(entries) != off + size:
                raise ValueError("CRC table size disagrees with the linked image")
            table_offset = start
        else:
            payload.extend(image[off:off + size])
    if entries is None:
        raise ValueError("missing CRC table load")
    return table_offset, entries


def load(path, nm, count):
    symbols = {}
    for line in subprocess.check_output([nm, "-P", path], text=True).splitlines():
        fields = line.split()
        if fields and fields[0] in ("tasuki_machine_image", "tasuki_machine_table", "tasuki_machine_block"):
            symbols[fields[0]] = int(fields[2], 16)
    image = bytearray(path.read_bytes())
    offset, entries = prepare(image, symbols["tasuki_machine_image"], symbols["tasuki_machine_table"],
                              symbols["tasuki_machine_block"], count)
    return image, offset, entries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, nargs="+", required=True)
    parser.add_argument("--outputs", type=Path, nargs="+", required=True)
    parser.add_argument("--nm", required=True)
    args = parser.parse_args()
    count = len(args.inputs)
    if count not in (1, 2) or len(args.outputs) != count:
        parser.error("expected one input and output per slot")
    slots = [load(path, args.nm, count) for path in args.inputs]
    # The v1 OTA format only relocates address words. Both images carry the
    # same A and B tables, selected by the executing bank at runtime.
    tables = b"".join(entries for _, _, entries in slots)
    for (image, offset, entries), output in zip(slots, args.outputs):
        if len(tables) != count * len(entries):
            raise ValueError("slot CRC table lengths differ")
        image[offset:offset + len(tables)] = tables
        output.write_bytes(image)


if __name__ == "__main__":
    main()
