# NUCLEO-H533RE: USB CDC console and I2C1 (no UART console, Ethernet or SD yet).
firmware_deps = [stm32_console_dep, stm32h5_dep, stm32h5_hal_dep, util_dep]
if 'usb' in features
  subdir('usb')
  firmware_deps += h533_usb_dep
  foreach component : ['pcd', 'pcd_ex', 'll_usb']
    firmware_deps += stm32h5_hal_components[component]
  endforeach
endif
# Keep this selection aligned with the peripherals main.c sets up.
foreach component : ['cortex', 'icache', 'rcc', 'rcc_ex', 'flash', 'flash_ex',
                     'gpio', 'dma', 'dma_ex', 'pwr', 'pwr_ex', 'exti']
  firmware_deps += stm32h5_hal_components[component]
endforeach

board_linker_script = files('STM32H533xx_FLASH.ld')
board_linker_path = meson.current_source_dir() / 'STM32H533xx_FLASH.ld'
board_sources = files(
  'Core/Src/main.c', 'Core/Src/stm32h5xx_it.c',
  'Core/Src/stm32h5xx_hal_msp.c',
  'Core/Src/syscalls.c', 'startup_stm32h533xx.s',
  'console.cpp', '../../../stm32h5/fault_handlers.S')
board_includes = include_directories('.', 'Core/Inc')
# CubeMX's system file, patched for the vector table (../meson.build).
board_system_source = meson.current_source_dir() / 'Core/Src/system_stm32h5xx.c'
board_args = []
