# NUCLEO-G0B1RE: UART console on the ST-LINK virtual COM port (USART2).
# Build-validated only; no G0 board has been attached.
firmware_deps = [stm32_console_dep, stm32g0_dep, stm32g0_hal_dep, util_dep]
# Keep this selection aligned with the peripherals CubeMX's main.c sets up.
foreach component : ['cortex', 'rcc', 'rcc_ex', 'flash', 'flash_ex', 'gpio', 'dma', 'dma_ex',
                     'pwr', 'pwr_ex', 'exti', 'uart', 'uart_ex']
  firmware_deps += stm32g0_hal_components[component]
endforeach

board_linker_script = files('STM32G0B1xE_FLASH.ld')
board_linker_path = meson.current_source_dir() / 'STM32G0B1xE_FLASH.ld'
# system_stm32g0xx.c leaves VTOR alone (no USER_VECT_TAB_ADDRESS), so it is
# compiled as CubeMX wrote it; the vector-table patch is for A/B images.
board_sources = files(
  'Core/Src/main.c', 'Core/Src/stm32g0xx_it.c',
  'Core/Src/stm32g0xx_hal_msp.c', 'Core/Src/system_stm32g0xx.c',
  'Core/Src/syscalls.c', 'startup_stm32g0b1xx.s',
  'console.cpp')
board_includes = include_directories('.', 'Core/Inc')
board_args = []
