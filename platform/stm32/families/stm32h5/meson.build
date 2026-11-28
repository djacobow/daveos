subdir('cmsis')
# Compiled into every board's firmware (platform/stm32/boards/meson.build).
stm32h5_board_sources = files('fault_handlers.S')
if stm32_board_support
  subdir('hal')
endif

stm32h5_lib = static_library('daveos-stm32h5', 'platform.cpp', 'crc32.cpp', 'reliability.cpp', 'otp.cpp',
  dependencies: [core_dep, stm32h5_cmsis_dep, otp_dep])
stm32h5_dep = declare_dependency(link_with: stm32h5_lib,
  dependencies: [core_dep, stm32h5_cmsis_dep, otp_dep])
