#!/usr/bin/env python3
"""Report linked memory use, stack bounds and allocation paths.

Region use comes from the linker map's memory regions and the ELF's
allocated sections: code and constants count in the region they run from,
initialized data in both its RAM region and the flash it is copied from, and
zero-initialized data in RAM. The stack takes whatever RAM is left (see
docs/guides/memory.md), so a RAM region's `used` is static data only.

    memory_report.py --elf <image.elf> --output <report.json>
    memory_report.py --summary <report.json>... --output <summary.md>

Direct call sites are evidence of possible use, not proof that paths execute.
Indirect calls and third-party private allocators require separate inspection.
Runtime heap-attempt counters and stack painting complement this static report.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess

ALLOCATORS = {'malloc', 'calloc', 'realloc', 'aligned_alloc', 'memalign', 'sbrk',
              '_malloc_r', '_calloc_r', '_realloc_r', '_memalign_r', '_sbrk', '_sbrk_r'}


def allocator(name):
    return name in ALLOCATORS or name.startswith(('operator new(', 'operator new[]('))


def symbols(text):
    result = {}
    for line in text.splitlines():
        match = re.match(r'^([0-9a-fA-F]+)\s+[A-Za-z?]\s+(.+)$', line)
        if match:
            result[match[2]] = int(match[1], 16)
    return result


def call_sites(text):
    caller = None
    result = []
    for line in text.splitlines():
        function = re.match(r'^[0-9a-fA-F]+ <(.+)>:', line)
        if function:
            caller = function[1]
        # Include tail calls as well as BL. Ignore local branches within a body.
        call = re.search(r'^\s*([0-9a-fA-F]+):.*\s(?:blx?|b)(?:\.[nw])?\s+[0-9a-fA-F]+ <(.+)>', line)
        if call and caller and allocator(call[2]):
            result.append(dict(caller=caller, callee=call[2], address=int(call[1], 16)))
    return result


def memory_regions(text):
    """Regions from a GNU ld map's "Memory Configuration" table."""
    regions = []
    lines = iter(text.splitlines())
    for line in lines:
        if line.strip() == 'Memory Configuration':
            break
    for line in lines:
        if line.startswith('Linker script and memory map'):
            break
        match = re.match(r'^(\S+)\s+0x([0-9a-fA-F]+)\s+0x([0-9a-fA-F]+)', line)
        if match and match[1] != '*default*':
            regions.append(dict(name=match[1], origin=int(match[2], 16), length=int(match[3], 16)))
    return regions


def sections(text):
    """Allocated sections from `objdump -h -w`: name, size, VMA, LMA, loaded."""
    result = []
    for line in text.splitlines():
        match = re.match(r'^\s*\d+\s+(\S+)\s+([0-9a-f]+)\s+([0-9a-f]+)\s+([0-9a-f]+)\s+'
                         r'[0-9a-f]+\s+\S+\s+(.*)$', line)
        if match and 'ALLOC' in match[5]:
            result.append(dict(name=match[1], size=int(match[2], 16), vma=int(match[3], 16),
                               lma=int(match[4], 16), load='LOAD' in match[5]))
    return result


def region_use(regions, allocated):
    """Bytes each region holds: every section at its run address, and loaded
    sections that are copied (LMA != VMA) also at their load address."""
    def find(address):
        for region in regions:
            if region['origin'] <= address < region['origin'] + region['length']:
                return region
        return None

    used = {region['name']: 0 for region in regions}
    for section in allocated:
        places = [section['vma']]
        if section['load'] and section['lma'] != section['vma']:
            places.append(section['lma'])
        for address in places:
            region = find(address)
            if region is not None and section['size']:
                used[region['name']] += section['size']
    return [dict(region, used=used[region['name']]) for region in regions]


def report(elf, nm, objdump, map_file=None):
    table = symbols(subprocess.check_output([nm, '-n', '-C', '--defined-only', str(elf)], text=True))
    disassembly = subprocess.check_output([objdump, '-d', '-C', str(elf)], text=True)
    for name in ('_sstack', '_estack', '_Min_Stack_Size', '_Min_Heap_Size'):
        if name not in table:
            raise ValueError(f'missing memory policy symbol: {name}')
    capacity = table['_estack'] - table['_sstack']
    if capacity < table['_Min_Stack_Size'] or table['_Min_Heap_Size'] != 0:
        raise ValueError('expected zero heap and sufficient minimum stack headroom')
    regions = []
    if map_file is not None and map_file.is_file():
        allocated = sections(subprocess.check_output([objdump, '-h', '-w', str(elf)], text=True))
        regions = region_use(memory_regions(map_file.read_text()), allocated)
    return dict(elf=str(elf), regions=regions, stack_bottom=table['_sstack'], stack_top=table['_estack'],
                stack_bytes=capacity, minimum_stack_bytes=table['_Min_Stack_Size'],
                reserved_heap_bytes=table['_Min_Heap_Size'],
                heap_attempt_counter=table.get('tasuki_heap_attempts'),
                allocators=sorted(name for name in table if allocator(name)),
                allocation_calls=call_sites(disassembly),
                caveat='Linked paths may be dormant. This report does not prove absence of allocation attempts; verify the _sbrk policy and runtime counters.')


def summary(reports, title):
    """A Markdown table: one row per image and region, then its stack."""
    lines = [f'### Memory: {title}', '',
             '| Image | Region | Used | Size | Use | Stack (minimum) |',
             '| --- | --- | ---: | ---: | ---: | ---: |']
    for result in reports:
        image = Path(result['elf']).name
        stack = f'{result["stack_bytes"]} ({result["minimum_stack_bytes"]})'
        for region in result['regions'] or [dict(name='-', used=0, length=0)]:
            share = f'{100 * region["used"] / region["length"]:.1f}%' if region['length'] else '-'
            lines.append(f'| {image} | {region["name"]} | {region["used"]} | {region["length"]} '
                         f'| {share} | {stack} |')
            image, stack = '', ''   # once per image
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--elf', type=Path)
    parser.add_argument('--map', type=Path,
                        help='linker map (default: the ELF path with .map); gives region use')
    parser.add_argument('--summary', type=Path, nargs='+', metavar='REPORT',
                        help='combine JSON reports into a Markdown table')
    parser.add_argument('--title', default='')
    parser.add_argument('--nm', default='arm-none-eabi-nm')
    parser.add_argument('--objdump', default='arm-none-eabi-objdump')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.summary:
        reports = [json.loads(path.read_text()) for path in args.summary]
        args.output.write_text(summary(reports, args.title))
        return
    if args.elf is None:
        parser.error('--elf or --summary is required')
    result = report(args.elf, args.nm, args.objdump, args.map or args.elf.with_suffix('.map'))
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    use = ', '.join(f'{r["name"]} {r["used"]}/{r["length"]}' for r in result['regions'])
    print(f'{args.elf.name}: {use + "; " if use else ""}stack {result["stack_bytes"]} bytes '
          f'(minimum {result["minimum_stack_bytes"]}); heap reservation 0; '
          f'{len(result["allocation_calls"])} linked allocation call sites')


if __name__ == '__main__':
    main()
