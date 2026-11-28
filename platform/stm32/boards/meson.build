# Board startup/peripheral support is a source dependency: it compiles in the
# consumer, whose appmain.h/appmain() supply the application entry point.
objcopy = find_program('objcopy')
# target.hpp: the board's LEDs, button and names from targets/ (board_config.h).
configure_file(output: 'target.hpp',
  command: [python, meson.project_source_root() / 'tools/target.py', 'header',
            '--board', board, '--output', '@OUTPUT@'])
board_system_source = ''
subdir(board)
# A board's CubeMX system_stm32h5xx.c points VTOR at the flash base, but
# DaveOS images also run from A/B slots. The generated file stays as CubeMX
# wrote it; the build replaces that one line with a call to
# daveos_set_vector_table() (platform/stm32/families/stm32h5/vector_table.cpp), which uses
# the image's own vector table. A board names its file in board_system_source.
# The patched file is a static library, not a source: slot B is linked from
# slot A's extracted objects, where a generated source would move and break
# the identical-layout rule the update packager relies on. Archives follow
# all objects in both links, so both keep the same layout.
stm32_system_lib = []
if board_system_source != ''
  vector_table_line = 'SCB->VTOR = FLASH_BASE | VECT_TAB_OFFSET;'
  if not fs.read(board_system_source).contains(vector_table_line)
    error(board_system_source + ' no longer contains "' + vector_table_line
          + '"; update the vector-table patch in platform/stm32/boards/meson.build')
  endif
  stm32_system_c = custom_target('system-patched', input: board_system_source,
    output: 'system_stm32h5xx.c', capture: true,
    # No backslashes: Meson rewrites them in custom_target arguments. Matching
    # from SCB->VTOR on keeps the line's indentation (`|` is literal in BRE).
    command: [find_program('sed'), '-e',
      's#SCB->VTOR = FLASH_BASE | VECT_TAB_OFFSET;.*#'
      + '{ extern void daveos_set_vector_table(void); daveos_set_vector_table(); }#',
      '@INPUT@'])
  # Not position-independent: the startup files call SystemInit before
  # copying .data, which is where a PIC library's GOT lives, so a GOT load
  # there reads zero. Absolute literals sit in flash.
  stm32_system_lib = static_library('daveos-board-system', stm32_system_c,
    meson.project_source_root() / 'platform/stm32/families/stm32h5/vector_table.cpp',
    include_directories: include_directories('../../..'),
    dependencies: stm32h5_cmsis_dep, pic: false)
endif
stm32_board_sources_dep = declare_dependency(sources: board_sources, link_with: stm32_system_lib,
  include_directories: [board_includes, include_directories('.')], dependencies: firmware_deps + [stm32_memory_dep],
  compile_args: board_args + cpu_flags + ['-U_GLIBCXX_ASSERTIONS', '-D_GLIBCXX_NO_ASSERTIONS'],
  link_args: cpu_flags + ['--specs=nosys.specs',
                         '-Wl,--gc-sections'])
stm32_board_dep = declare_dependency(dependencies: stm32_board_sources_dep,
  link_args: ['-T' + board_linker_path])
stm32_board_linker_script = board_linker_script
stm32_board_aux_images = firmware_images
meson.override_dependency('daveos-board', stm32_board_dep)
meson.override_dependency('daveos-stm32-console', stm32_console_dep)
meson.override_dependency('daveos-stm32-uart', stm32_uart_console_dep)
if 'usb' in features
  meson.override_dependency('daveos-stm32-usb', stm32_usb_console_dep)
endif
