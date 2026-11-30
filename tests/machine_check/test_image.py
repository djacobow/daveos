"""Exercise the post-link step with real ELF load addresses and alignment gaps."""
import shutil
from pathlib import Path
import struct
import subprocess
import sys
import zlib

import pytest

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "arm-none-eabi-"
pytestmark = pytest.mark.skipif(not shutil.which(PREFIX + "as"), reason="needs ARM binutils")


def run(tool, *args):
    subprocess.run([PREFIX + tool, *args], check=True)


@pytest.mark.parametrize("count", [1, 2])
@pytest.mark.parametrize("block", [127, 256, 2048])
def test_sealed_images(tmp_path, count, block):
    work = tmp_path
    source = work / "app.S"
    source.write_text("""
.section .vectors,"a"
.word 0x20002000, start+1
.section .text
.balign 16
start:
.space 253, 0x47
.section .data
.word start
""")
    obj = work / "app.o"
    run("as", "-o", obj, source)
    inputs, outputs = [], []
    for slot in range(count):
        origin = 0x08000000 + slot * 0x100000
        script = work / f"slot{slot}.ld"
        script.write_text(f"""
MEMORY {{
 FLASH (rx) : ORIGIN = {origin:#x}, LENGTH = 64K
 RAM (rw) : ORIGIN = 0x20000800, LENGTH = 8K
}}
SECTIONS {{
 .vectors : {{ *(.vectors) }} > FLASH
 .text : {{ *(.text) . = ALIGN(4); }} > FLASH
 .data : {{ *(.data) }} > RAM AT> FLASH
 _sstack = .; _estack = ORIGIN(RAM) + LENGTH(RAM);
}}
""")
        inputs.append(work / f"raw{slot}")
        outputs.append(work / f"app{slot}.elf")
        run("ld", "--defsym=tasuki_machine_guard=1024", f"--defsym=tasuki_machine_block={block}", f"--defsym=tasuki_machine_tables={count}",
            "-T", script, "-T", ROOT / "platform/stm32/machine_check/table.ld",
            "-o", inputs[-1], obj)
    subprocess.run([sys.executable, ROOT / "tools/machine_crc.py", "--nm", PREFIX + "nm",
                    "--inputs", *inputs, "--outputs", *outputs], check=True)
    tables = []
    binaries = []
    for elf in outputs:
        binary, ihex, back = (elf.with_suffix(s) for s in (".bin", ".hex", ".back"))
        run("objcopy", "-O", "binary", elf, binary)
        run("objcopy", "-O", "ihex", elf, ihex)
        # Make even an omitted zero byte visible on roundtrip.
        run("objcopy", "-I", "ihex", "-O", "binary", "--gap-fill", "0xff", ihex, back)
        data = binary.read_bytes()
        assert back.read_bytes() == data
        # 16-byte aligned .text, 256 bytes, followed by the .data load.
        payload = data[:276]
        table = b"".join(struct.pack("<I", zlib.crc32(payload[i:i+block]))
                         for i in range(0, len(payload), block))
        assert len(data) == len(payload) + len(table) * count
        tables.append(table)
        binaries.append(data)
    for binary in binaries:
        assert binary[276:] == b"".join(tables)
    if count == 2:
        assert tables[0] != tables[1]
