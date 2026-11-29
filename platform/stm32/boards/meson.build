# Board startup/peripheral support is a source dependency: it compiles in the
# consumer, whose appmain.h/appmain() supply the application entry point.
objcopy = find_program('objcopy')
# target.hpp: the board's LEDs, button and names from targets/ (board_config.h).
configure_file(output: 'target.hpp',
  command: [python, meson.project_source_root() / 'tools/target.py', 'header',
            '--board', board, '--output', '@OUTPUT@'])
# A board is described by its board.yaml `build:` section (docs/design/targets.md,
# "Board builds"): tools/target.py resolves it for the selected features into
# board_* lines, paths relative to the board directory. Each board gets the
# family's platform library, HAL driver and fault handlers, and the console;
# selected features add their Tasuki dependencies.
family_hal = get_variable(platform + '_hal_components')
firmware_deps = [stm32_console_dep, get_variable(platform + '_dep'),
                 get_variable(platform + '_hal_dep'), util_dep]
foreach component : target.get('board_hal', [])
  if not family_hal.has_key(component)
    error(board + '/board.yaml names HAL component \'' + component + '\', which '
          + platform + '/hal/meson.build does not provide')
  endif
  firmware_deps += family_hal[component]
endforeach
if 'usb' in features
  firmware_deps += stm32_usb_console_dep
endif
if 'net' in features
  firmware_deps += stm32_ethernet_dep
endif
board_sources = get_variable(platform + '_board_sources')
foreach source : target.get('board_sources', [])
  board_sources += files(board / source)
endforeach
board_include_paths = []
foreach path : target.get('board_includes', [])
  board_include_paths += board / path
endforeach
board_args = []
foreach define : target.get('board_defines', [])
  board_args += '-D' + define
endforeach
board_linker_script = files(board / target['board_linker_script'][0])
board_linker_path = meson.current_source_dir() / board / target['board_linker_script'][0]
board_system_source = ''
if target.has_key('board_system_source')
  board_system_source = meson.current_source_dir() / board / target['board_system_source'][0]
endif
# What the description cannot say (the H755's sleeping M4 image and patched
# hal_conf.h) lives in an optional meson.build in the board directory, which
# may add to board_sources, firmware_deps and firmware_images.
if fs.is_file(board / 'meson.build')
  subdir(board)
endif
board_includes = include_directories(board_include_paths)
# A board's CubeMX system_stm32h5xx.c points VTOR at the flash base, but
# Tasuki images also run from A/B slots. The generated file stays as CubeMX
# wrote it; the build replaces that one line with a call to
# tasuki_set_vector_table() (platform/stm32/families/stm32h5/vector_table.cpp), which uses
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
      + '{ extern void tasuki_set_vector_table(void); tasuki_set_vector_table(); }#',
      '@INPUT@'])
  # Not position-independent: the startup files call SystemInit before
  # copying .data, which is where a PIC library's GOT lives, so a GOT load
  # there reads zero. Absolute literals sit in flash.
  stm32_system_lib = static_library('tasuki-board-system', stm32_system_c,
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
meson.override_dependency('tasuki-board', stm32_board_dep)
meson.override_dependency('tasuki-stm32-console', stm32_console_dep)
meson.override_dependency('tasuki-stm32-uart', stm32_uart_console_dep)
if 'usb' in features
  meson.override_dependency('tasuki-stm32-usb', stm32_usb_console_dep)
endif
