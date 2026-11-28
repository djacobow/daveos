# STM32 support: vendor-wide pieces, then the family adapter (families/), then
# board support (boards/) when the build provides it.
subdir('memory')
if stm32_board_support and 'usb' in features
  subdir('usb')
endif
if 'net' in features
  subdir('ethernet')
endif
subdir('families' / platform)
if stm32_board_support
  subdir('console')
  subdir('boards')
endif
