project('daveos', 'cpp', version: '0.1.0', meson_version: '>=1.3',
  default_options: ['cpp_std=c++20', 'cpp_eh=none', 'warning_level=3', 'buildtype=debug'])

python = import('python').find_installation('python3')
platform = get_option('platform')
board = get_option('board')
if platform == 'stm32'
  if not meson.is_cross_build() or host_machine.cpu_family() != 'arm'
    error('STM32 requires the meson/stm32.ini ARM cross file')
  endif
  add_languages('c', native: false)
  # Select one CPU/ABI consistently for all libraries and the application.
  # The H755's sleeping M4 overrides these flags on its own target.
  # Board -> chip family, until target descriptions (docs/design/targets.md).
  platform = {'nucleo-h563zi': 'stm32h5', 'nucleo-h503rb': 'stm32h5',
              'nucleo-h755zi-q': 'stm32h7'}[board]
  if platform == 'stm32h5'
    cpu_flags = ['-mcpu=cortex-m33', '-mfpu=fpv5-sp-d16']
  else
    cpu_flags = ['-mcpu=cortex-m7', '-mfpu=fpv5-d16']
  endif
  cpu_flags += ['-mthumb', '-mfloat-abi=hard', '-Os', '-g3']
  add_project_arguments(cpu_flags + ['-ffreestanding', '-ffunction-sections',
    '-fdata-sections'], language: ['c', 'cpp'])
  # Apply to libraries too: GCC's assertion reporter pulls in allocating
  # exception/stdio machinery even with C++ exceptions disabled. Our explicit
  # validation and the existing C-assert policy are unchanged.
  add_project_arguments(['-U_GLIBCXX_ASSERTIONS', '-D_GLIBCXX_NO_ASSERTIONS'], language: 'cpp')
  add_project_link_arguments(cpu_flags, language: ['c', 'cpp'])
endif

# Feature selection. One entry per feature: 'stm32' (needs an STM32 build),
# 'boards' (supported boards), 'requires' (other features), 'bootloader'
# (needs -Dbootloader=true). Order here is the resolved order.
is_stm32 = platform in ['stm32h5', 'stm32h7']
feature_order = ['uart', 'usb', 'net', 'tcp', 'health', 'sd', 'sd-dma', 'fatfs', 'file-transfer',
                 'i2c-adc', 'ssd1306', 'nca9555', 'gpio-loopback', 'i2c-bitbang', 'remote-bus', 'stream-bridge', 'ota',
                 'otp-emulator', 'otp-h563']
# NUCLEO-H503RB (32 KiB RAM) supports usb and ssd1306 so far.
full_boards = ['nucleo-h563zi', 'nucleo-h755zi-q']
feature_rules = {
  'uart': {'stm32': true, 'boards': full_boards},
  'usb': {'stm32': true},
  'net': {'boards': full_boards},
  'tcp': {'requires': ['net']},
  'health': {'stm32': true, 'boards': full_boards},
  'sd': {'stm32': true, 'boards': full_boards},
  'sd-dma': {'stm32': true, 'requires': ['sd']},
  # On STM32 the example mounts the SD card; host builds use file images.
  'fatfs': {'requires': is_stm32 ? ['sd'] : []},
  'file-transfer': {'stm32': true, 'requires': ['net', 'fatfs']},
  'ssd1306': {'stm32': true},
  'i2c-adc': {'stm32': true, 'boards': ['nucleo-h563zi']},
  # NCA9555 expander on I2C4 (PF14/PF15) of the H755 fixture; docs/design/io.md.
  'nca9555': {'stm32': true, 'boards': ['nucleo-h755zi-q']},
  # PA8-PE11 resistor on the H755 fixture: io::gpio::Line loopback (`wire`).
  'gpio-loopback': {'stm32': true, 'boards': ['nucleo-h755zi-q']},
  # I2C1 as software I2C on PB8/PB9 (examples/stm32_console/bitbang.io.yaml).
  'i2c-bitbang': {'stm32': true, 'boards': full_boards},
  # Two-board remote bus (docs/spec/io.md "Remote bus"): each board serves its
  # I2C1 and LD3 over UDP and uses the other's; the H755 reads the H563's
  # MCP3425 and the H563 drives the H755's SSD1306.
  'remote-bus': {'stm32': true, 'requires': ['net']},
  # TCP 2000 bridged to the USB CDC port, which leaves the console (byte
  # streams, docs/spec/io.md); the host's echo of the USB port loops it back.
  'stream-bridge': {'stm32': true, 'requires': ['net', 'usb']},
  'ota': {'stm32': true, 'bootloader': true},
  'otp-emulator': {'stm32': true, 'boards': ['nucleo-h563zi'], 'bootloader': true},
  'otp-h563': {'stm32': true, 'boards': ['nucleo-h563zi'], 'bootloader': true},
}
requested_features = []
foreach name : get_option('features')
  if name == 'default'
    if is_stm32
      requested_features += board == 'nucleo-h503rb' ? ['usb'] : ['uart', 'usb', 'health']
    endif
  else
    requested_features += name
  endif
endforeach
features = []
foreach name : feature_order
  if name in requested_features
    features += name
  endif
endforeach
foreach name : features
  rule = feature_rules[name]
  if rule.get('stm32', false) and not is_stm32
    error('Feature ' + name + ' requires an STM32 build (-Dplatform=stm32)')
  endif
  supported_boards = rule.get('boards', [])
  if is_stm32 and supported_boards.length() > 0 and board not in supported_boards
    error('Feature ' + name + ' is not supported on ' + board
      + ' (supported: ' + ', '.join(supported_boards) + ')')
  endif
  foreach required : rule.get('requires', [])
    if required not in features
      error('Feature ' + name + ' requires ' + required)
    endif
  endforeach
  if rule.get('bootloader', false) and not get_option('bootloader')
    error('Feature ' + name + ' requires -Dbootloader=true')
  endif
endforeach
if 'ota' in features and 'net' not in features and 'fatfs' not in features
  error('Feature ota needs an upload source: add net (TCP) or fatfs (SD file)')
endif
if 'otp-emulator' in features and 'otp-h563' in features
  error('Features otp-emulator and otp-h563 are mutually exclusive')
endif
if get_option('otp_programming') and 'otp-h563' not in features
  error('otp_programming requires the otp-h563 feature')
endif
message('Features: ' + (features.length() > 0 ? ', '.join(features) : 'none'))

subdir('tools')
subdir('lib')
firmware_images = []
memory_audit_images = []
subdir('platform')
if get_option('bootloader')
  if platform not in ['stm32h5', 'stm32h7'] or not get_option('examples')
    error('Bootloader requires STM32 and examples=true')
  endif
  if board == 'nucleo-h503rb'
    error('The H503 has no bootloader or A/B layout yet; use -Dbootloader=false')
  endif
  subdir('apps/bootloader' / board)
endif
# Stable dependency names for applications using DaveOS as a Meson subproject.
meson.override_dependency('daveos-core', core_dep)
meson.override_dependency('daveos-console', console_dep)
if 'net' in features
  meson.override_dependency('daveos-network', network_dep)
endif
if platform in ['host', 'fake']
  meson.override_dependency('daveos-fake', fake_dep)
  if platform == 'host'
    meson.override_dependency('daveos-host', host_dep)
  endif
elif platform == 'stm32h5'
  meson.override_dependency('daveos-stm32h5', stm32h5_dep)
else
  meson.override_dependency('daveos-stm32h7', stm32h7_dep)
endif
if get_option('examples')
  subdir('examples')
endif
if get_option('examples') and firmware_images.length() > 0
  subdir('tools/programming')
endif
if memory_audit_images.length() > 0
  subdir('tools/memory')
endif
if platform in ['stm32h5', 'stm32h7']
  subdir('tests/arm')
elif get_option('tests')
  subdir('tests')
endif
