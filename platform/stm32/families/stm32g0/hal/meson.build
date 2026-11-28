# Source dependencies are compiled in each target with its own HAL configuration.
hal_root = '../../../../../third_party/STM32CubeG0/Drivers/STM32G0xx_HAL_Driver'
stm32g0_hal_dep = declare_dependency(
  sources: files(hal_root / 'Src/stm32g0xx_hal.c'),
  include_directories: include_directories(hal_root / 'Inc', hal_root / 'Inc/Legacy'),
  compile_args: ['-DUSE_HAL_DRIVER'],
  dependencies: stm32g0_cmsis_dep,
)
stm32g0_hal_components = {}
foreach component : ['cortex', 'rcc', 'rcc_ex', 'flash', 'flash_ex', 'gpio', 'dma', 'dma_ex',
                     'pwr', 'pwr_ex', 'exti', 'uart', 'uart_ex']
  stm32g0_hal_components += {component: declare_dependency(
    sources: files(hal_root / 'Src/stm32g0xx_hal_' + component + '.c'))}
endforeach
