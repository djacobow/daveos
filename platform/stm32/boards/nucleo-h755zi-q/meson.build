# What board.yaml cannot say about the NUCLEO-H755ZI-Q; the generic board
# build (../meson.build) runs this after resolving the description.

# The Cortex-M4 image: it sleeps, and is programmed beside the M7's.
subdir('CM4')

# CubeMX writes `#define ETH_RX_DESC_CNT 4U` into hal_conf.h unconditionally
# (it is an Ethernet IP setting, and DaveOS, not CubeMX, sets up the MAC); the
# Ethernet driver needs 8 (platform/stm32/ethernet/driver.cpp asserts it). The
# build uses a copy with that line changed. It is written to this directory's
# build output, which the description's `.` include puts ahead of
# CM7/Core/Inc, and is listed as a source so it exists before anything
# compiles.
hal_conf_source = meson.current_source_dir() / 'CM7/Core/Inc/stm32h7xx_hal_conf.h'
if not fs.read(hal_conf_source).contains('#define ETH_RX_DESC_CNT         4U')
  error(hal_conf_source + ' no longer defines ETH_RX_DESC_CNT as 4U; update the '
        + 'hal_conf.h patch in platform/stm32/boards/nucleo-h755zi-q/meson.build')
endif
board_sources += custom_target('hal-conf-patched', input: hal_conf_source,
  output: 'stm32h7xx_hal_conf.h', capture: true,
  # No backslashes: Meson rewrites them in custom_target arguments.
  command: [find_program('sed'), '-e',
    's|^#define ETH_RX_DESC_CNT  *4U|#define ETH_RX_DESC_CNT         8U|', '@INPUT@'])
