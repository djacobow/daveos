"""Static audit parsing must distinguish direct allocator calls from pool names."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import memory_report


def test_symbols_include_absolute_stack_bounds():
    table = memory_report.symbols('''20001000 ? _sstack
20020000 A _estack
00000000 A _Min_Heap_Size
08001234 T operator new(unsigned int)
         U not_defined
''')
    assert table['_estack'] - table['_sstack'] == 0x1f000
    assert table['_Min_Heap_Size'] == 0
    assert 'not_defined' not in table


def test_allocation_calls_include_tail_calls_without_confusing_lwip_pools():
    sites = memory_report.call_sites('''08001000 <startup>:
 8001000: f000 f801 bl 8002000 <malloc>
08003000 <malloc>:
 8003000: f000 b800 b.w 8004000 <_malloc_r>
08004000 <_malloc_r>:
 8004000: d001 beq.n 8004006 <_malloc_r+0x6>
08005000 <poll>:
 8005000: f000 f800 bl 8006000 <memp_malloc>
 8005004: 4798 blx r3
 8005006: f000 f800 bl 8007000 <operator new(unsigned int)>
''')
    assert [(s['caller'], s['callee']) for s in sites] == [
        ('startup', 'malloc'), ('malloc', '_malloc_r'), ('poll', 'operator new(unsigned int)')]


MAP = """Memory Configuration

Name             Origin             Length             Attributes
RAM              0x20000800         0x00001000         xrw
FLASH            0x08000000         0x00010000         xr
*default*        0x00000000         0xffffffff

Linker script and memory map
"""

SECTIONS = """Idx Name            Size      VMA       LMA       File off  Algn  Flags
  0 .isr_vector     00000100  08000000  08000000  00001000  2**0  CONTENTS, ALLOC, LOAD, READONLY, DATA
  1 .text           00000f00  08000100  08000100  00001100  2**3  CONTENTS, ALLOC, LOAD, READONLY, CODE
  2 .data           00000040  20000800  08001000  00002000  2**2  CONTENTS, ALLOC, LOAD, DATA
  3 .bss            00000200  20000840  08001040  00002040  2**2  ALLOC
  4 .stack          00000000  20000a40  20000a40  00002040  2**0  CONTENTS
  5 .debug_info     00001000  00000000  00000000  00003000  2**0  CONTENTS, READONLY, DEBUGGING
"""


def test_region_use_counts_data_in_ram_and_its_flash_copy():
    regions = memory_report.region_use(memory_report.memory_regions(MAP),
                                       memory_report.sections(SECTIONS))
    assert [(r['name'], r['used'], r['length']) for r in regions] == [
        ('RAM', 0x240, 0x1000), ('FLASH', 0x1040, 0x10000)]


def test_summary_names_each_image_once():
    report = dict(elf='build/x/app.elf', stack_bytes=3000, minimum_stack_bytes=1024,
                  regions=[dict(name='RAM', used=512, length=4096),
                           dict(name='FLASH', used=4160, length=65536)])
    table = memory_report.summary([report], 'board: uart')
    assert '| app.elf | RAM | 512 | 4096 | 12.5% | 3000 (1024) |' in table
    assert '|  | FLASH | 4160 | 65536 | 6.3% |  |' in table
