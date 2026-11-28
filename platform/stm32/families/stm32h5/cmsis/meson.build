stm32h5_cmsis_dep = declare_dependency(
  include_directories: include_directories(
    '../../../../../third_party/STM32CubeH5/Drivers/CMSIS/Include',
    '../../../../../third_party/STM32CubeH5/Drivers/CMSIS/Device/ST/STM32H5xx/Include'),
  # The board's chip description names the device (targets/chips).
  compile_args: ['-D' + cmsis_define,
                 '-DDAVEOS_CMSIS_HEADER="' + cmsis_define.to_lower() + '.h"'],
)
