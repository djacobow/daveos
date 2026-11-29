subdir('cmsis')
# Compiled into every board's firmware (platform/stm32/boards/meson.build).
stm32h7_board_sources = files('fault_handlers.S')
if stm32_board_support
  subdir('hal')
endif

stm32h7_lib = static_library('tasuki-stm32h7', 'platform.cpp', 'reliability.cpp', 'flash.cpp', 'crc32.cpp',
  dependencies: [core_dep, util_dep, stm32h7_cmsis_dep],
  cpp_args: ['-DCORE_CM7', '-fno-freestanding'])
stm32h7_dep = declare_dependency(link_with: stm32h7_lib,
  dependencies: [core_dep, util_dep, stm32h7_cmsis_dep])
