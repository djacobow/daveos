stm32h7_cmsis_dep = declare_dependency(
  include_directories: include_directories(
    '../../../../../third_party/STM32CubeH7/Drivers/CMSIS/Include',
    '../../../../../third_party/STM32CubeH7/Drivers/CMSIS/Device/ST/STM32H7xx/Include'),
  # The board's chip description names the device (targets/chips).
  compile_args: ['-D' + cmsis_define],
)
