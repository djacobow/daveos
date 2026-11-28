firmware_deps = [stm32_console_dep, stm32h5_dep, stm32h5_hal_dep, util_dep]
if 'usb' in features
  subdir('usb')
  firmware_deps += h563_usb_dep
  foreach component : ['pcd', 'pcd_ex', 'll_usb']
    firmware_deps += stm32h5_hal_components[component]
  endforeach
endif
if 'net' in features
  subdir('ethernet')
  firmware_deps += [stm32h5_hal_components['eth'], stm32h5_hal_components['eth_ex']]
endif
# Keep this selection aligned with CubeMX's enabled peripherals.
foreach component : ['cortex', 'icache', 'rcc', 'rcc_ex', 'flash', 'flash_ex',
                     'gpio', 'dma', 'dma_ex', 'pwr', 'pwr_ex', 'exti', 'uart', 'uart_ex']
  firmware_deps += stm32h5_hal_components[component]
endforeach

board_linker_script = files('STM32H563xx_FLASH.ld')
board_linker_path = meson.current_source_dir() / 'STM32H563xx_FLASH.ld'
board_sources = files(
  'Core/Src/main.c', 'Core/Src/stm32h5xx_it.c',
  'Core/Src/stm32h5xx_hal_msp.c',
  'Core/Src/syscalls.c', 'startup_stm32h563xx.s',
  'console.cpp', '../../families/stm32h5/fault_handlers.S')
board_includes = include_directories('.', 'Core/Inc')
# CubeMX's system file, patched for the vector table (../meson.build).
board_system_source = meson.current_source_dir() / 'Core/Src/system_stm32h5xx.c'
board_args = []
