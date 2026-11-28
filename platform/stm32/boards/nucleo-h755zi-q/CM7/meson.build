firmware_deps = [stm32_console_dep, stm32h7_dep, stm32h7_hal_dep]
if 'usb' in features
  subdir('usb')
  firmware_deps += h755_usb_dep
  foreach component : ['pcd', 'pcd_ex', 'll_usb']
    firmware_deps += stm32h7_hal_components[component]
  endforeach
endif
if 'net' in features
  subdir('ethernet')
  firmware_deps += [stm32h7_hal_components['eth'], stm32h7_hal_components['eth_ex']]
endif
foreach component : ['cortex', 'hsem', 'rcc', 'rcc_ex', 'flash', 'flash_ex',
                     'gpio', 'dma', 'dma_ex', 'pwr', 'pwr_ex', 'exti', 'uart', 'uart_ex']
  firmware_deps += stm32h7_hal_components[component]
endforeach
board_linker_script = files('stm32h755xx_flash_CM7.ld')
board_linker_path = meson.current_source_dir() / 'stm32h755xx_flash_CM7.ld'
board_sources = files(
  'Core/Src/main.c', 'Core/Src/stm32h7xx_it.c',
  'Core/Src/stm32h7xx_hal_msp.c', 'Core/Src/syscalls.c',
  '../Common/Src/system_stm32h7xx_dualcore_boot_cm4_cm7.c',
  'Core/Startup/startup_stm32h755xx_CM7.s', 'console.cpp', '../../../families/stm32h7/fault_handlers.S')
# CubeMX writes `#define ETH_RX_DESC_CNT 4U` into hal_conf.h unconditionally
# (it is an Ethernet IP setting, and DaveOS, not CubeMX, sets up the MAC); the
# Ethernet driver needs 8 (platform/stm32/ethernet/driver.cpp asserts it). The
# build uses a copy with that line changed. It is written to this directory's
# build output, which include_directories('.') puts ahead of Core/Inc, and is
# listed as a source so it exists before anything compiles.
hal_conf_source = meson.current_source_dir() / 'Core/Inc/stm32h7xx_hal_conf.h'
if not fs.read(hal_conf_source).contains('#define ETH_RX_DESC_CNT         4U')
  error(hal_conf_source + ' no longer defines ETH_RX_DESC_CNT as 4U; update the '
        + 'hal_conf.h patch in platform/stm32/boards/nucleo-h755zi-q/CM7/meson.build')
endif
board_sources += custom_target('hal-conf-patched', input: hal_conf_source,
  output: 'stm32h7xx_hal_conf.h', capture: true,
  # No backslashes: Meson rewrites them in custom_target arguments.
  command: [find_program('sed'), '-e',
    's|^#define ETH_RX_DESC_CNT  *4U|#define ETH_RX_DESC_CNT         8U|', '@INPUT@'])
board_includes = include_directories('.', 'Core/Inc')
board_args = ['-DCORE_CM7', '-DUSE_PWR_DIRECT_SMPS_SUPPLY', '-DUSER_VECT_TAB_ADDRESS']
