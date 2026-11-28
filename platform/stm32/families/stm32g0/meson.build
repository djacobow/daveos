subdir('cmsis')
# Compiled into every board's firmware (platform/stm32/boards/meson.build);
# the G0 has no fault handlers of its own yet (TODO.md).
stm32g0_board_sources = []
if stm32_board_support
  subdir('hal')
endif

# atomic.c supplies the __atomic_* calls GCC emits for read-modify-write
# atomics on ARMv6-M (no LDREX/STREX). Linked as a whole so a call from any
# library resolves regardless of archive order.
stm32g0_atomic = static_library('daveos-stm32g0-atomic', 'atomic.c',
  include_directories: include_directories('../../../..'), dependencies: stm32g0_cmsis_dep)
stm32g0_lib = static_library('daveos-stm32g0', 'platform.cpp',
  dependencies: [core_dep, stm32g0_cmsis_dep])
stm32g0_dep = declare_dependency(link_with: stm32g0_lib, link_whole: stm32g0_atomic,
  dependencies: [core_dep, stm32g0_cmsis_dep])
