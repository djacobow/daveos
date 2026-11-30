nm = find_program('nm')
objdump = find_program('objdump')
# One JSON report per image (region use from its linker map, stack bounds,
# allocation call sites), then memory-summary.md: a table for the whole build
# that CI adds to its job summary (docs/guides/memory.md).
memory_reports = []
foreach image : memory_audit_images
  image_name = fs.stem(image.full_path())
  memory_reports += custom_target(image_name + '-memory',
    input: image, output: image_name + '-memory.json',
    command: [python, files('../memory_report.py'), '--elf', '@INPUT@',
      '--nm', nm, '--objdump', objdump, '--output', '@OUTPUT@'],
    build_by_default: true)
endforeach
memory_title = board + (fixture != '' ? ' + ' + fixture : '') + ': '
memory_title += features.length() > 0 ? ', '.join(features) : 'no features'
memory_title += get_option('bootloader') ? ' (bootloader)' : ''
memory_title += get_option('logging') ? '' : ' (no logging)'
memory_summary = custom_target('memory-summary', input: memory_reports,
  output: 'memory-summary.md',
  command: [python, files('../memory_report.py'), '--summary', '@INPUT@',
    '--title', memory_title, '--output', '@OUTPUT@'],
  build_by_default: true)
alias_target('memory-report', memory_reports + [memory_summary])
