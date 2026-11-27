stm32h5_cmsis_dep = declare_dependency(
  include_directories: include_directories(
    '../../../third_party/STM32CubeH5/Drivers/CMSIS/Include',
    '../../../third_party/STM32CubeH5/Drivers/CMSIS/Device/ST/STM32H5xx/Include'),
  # The board selects the device; stm32h5xx.h includes its header.
  compile_args: [board == 'nucleo-h503rb' ? '-DSTM32H503xx' : '-DSTM32H563xx'],
)
