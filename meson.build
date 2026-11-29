project('tasuki', 'cpp', version: '0.1.0', meson_version: '>=1.3',
  default_options: ['cpp_std=c++20', 'cpp_eh=none', 'warning_level=3', 'buildtype=debug'])

python = import('python').find_installation('python3')
fs = import('fs')
platform = get_option('platform')
board = get_option('board')

# Target descriptions (targets/, docs/spec/targets.md) give the board's chip
# family, CPU flags and CMSIS device, and resolve the requested features
# against the board and its chip, or explain what cannot be built.
# An application build (docs/spec/apps.md): an app's project passes its
# description and sources; Tasuki builds that firmware, not its own checks.
app_description = get_option('app_description')
app_mode = app_description != ''
target_args = ['meson', '--platform', platform,
               '--features', ','.join(get_option('features'))]
if board != ''
  target_args += ['--board', board]
endif
if app_mode
  target_args += ['--app', app_description]
endif
if get_option('bootloader')
  target_args += ['--bootloader']
endif
if get_option('fixture') != ''
  target_args += ['--fixture', get_option('fixture')]
endif
target_run = run_command(python, meson.project_source_root() / 'tools/target.py', target_args,
  check: false)
if target_run.returncode() != 0
  error('Target configuration:\n' + target_run.stderr().strip())
endif
target = {}
foreach line : target_run.stdout().strip().split('\n')
  # The key, then the rest of the line (without list.slice(), Meson 1.10).
  parts = line.split(' ')
  rest = []
  foreach index : range(1, parts.length())
    rest += parts[index]
  endforeach
  target += {parts[0]: target.get(parts[0], []) + [' '.join(rest)]}
endforeach
foreach description : target['input']
  fs.read(description)  # reconfigure when a description changes
endforeach
platform = target['platform'][0]
board = target.get('board', [''])[0]
# An app's own board (docs/spec/apps.md#an-apps-own-board) is a directory
# outside Tasuki; tools take it by path. A Tasuki board's directory is
# relative to this repository, and tools take its name.
board_directory = target.get('board_directory', [''])[0]
board_is_app = board_directory != '' and fs.is_absolute(board_directory)
board_ref = board_is_app ? board_directory : board
features = target.get('feature', [])
# The selected test fixture: its IO additions and the facts components key on.
fixture = target.get('fixture', [''])[0]
fixture_io = target.get('fixture_io', [])
fixture_has = target.get('fixture_has', [])
# STM32 families (targets/families); each has platform/<family>.
is_stm32 = platform in ['stm32h5', 'stm32h7', 'stm32g0']
# An app's cross file (written by tools/app.py) gives every project in the
# build the board's CPU flags, and names the board it was written for.
if app_mode and is_stm32
  cross_board = meson.get_external_property('tasuki_board', '')
  if cross_board == ''
    warning('This app build has no board cross file, so code the app compiles '
            + 'itself gets no CPU flags; configure with tools/app.py setup')
  elif cross_board != board
    error('The cross file is for ' + cross_board + ' but the build resolves ' + board
          + '; re-run tools/app.py setup (use --board to change board)')
  endif
endif

if is_stm32
  if not meson.is_cross_build() or host_machine.cpu_family() != 'arm'
    error('STM32 requires the meson/stm32.ini ARM cross file')
  endif
  add_languages('c', native: false)
  # Select one CPU/ABI consistently for all libraries and the application.
  # The H755's sleeping M4 overrides these flags on its own target.
  cmsis_define = target['cmsis_define'][0]
  cpu_flags = target['cpu_flag'] + ['-mthumb', '-mfloat-abi=' + target['float_abi'][0],
                                    '-Os', '-g3']
  add_project_arguments(cpu_flags + ['-ffreestanding', '-ffunction-sections',
    '-fdata-sections'], language: ['c', 'cpp'])
  # The chip's flash and main RAM (TASUKI_FLASH_BASE, _SIZE, _BANK_SIZE,
  # TASUKI_RAM_BASE, _END), from its description.
  memory_args = []
  foreach define : target.get('memory_define', [])
    memory_args += '-D' + define
  endforeach
  add_project_arguments(memory_args, language: ['c', 'cpp'])
  # Apply to libraries too: GCC's assertion reporter pulls in allocating
  # exception/stdio machinery even with C++ exceptions disabled. Our explicit
  # validation and the existing C-assert policy are unchanged.
  add_project_arguments(['-U_GLIBCXX_ASSERTIONS', '-D_GLIBCXX_NO_ASSERTIONS'], language: 'cpp')
  add_project_link_arguments(cpu_flags, language: ['c', 'cpp'])
endif
if get_option('otp_programming') and 'otp' not in features
  error('otp_programming requires the otp feature')
endif
# Each feature with where it came from (docs/spec/apps.md#feature-resolution).
feature_sources = {}
foreach line : target.get('feature_source', [])
  parts = line.split(' ')
  rest = []
  foreach index : range(1, parts.length())
    rest += parts[index]
  endforeach
  feature_sources += {parts[0]: ' '.join(rest)}
endforeach
feature_report = []
foreach name : features
  feature_report += ['  ' + name + ': ' + feature_sources.get(name, '?')]
endforeach
message('Features' + (features.length() > 0 ? ':\n' + '\n'.join(feature_report) : ': none')
  + (fixture != '' ? '\nFixture ' + fixture + ' (' + ', '.join(fixture_has) + ')' : ''))

subdir('tools')
subdir('lib')
firmware_images = []
memory_audit_images = []
# Board support (Nucleo startup, HAL, console sources) for the bootloader,
# external consumers and app builds.
stm32_board_support = get_option('stm32_support') or app_mode
subdir('platform')
if get_option('bootloader')
  if not is_stm32 or not stm32_board_support
    error('Bootloader requires STM32 and stm32_support=true or an app build')
  endif
  # A board's own bootloader (the dual-core H755's), else its family's, which
  # serves every other board with an A/B layout, including an app's own.
  if not board_is_app and fs.is_dir('apps/bootloader' / board)
    subdir('apps/bootloader' / board)
  else
    if not fs.is_dir('apps/bootloader' / platform)
      error('No bootloader for ' + board + ' (' + platform + ' has no family bootloader)')
    endif
    subdir('apps/bootloader' / platform)
  endif
endif
if app_mode
  subdir('apps/app')
endif
# Stable dependency names for applications using Tasuki as a Meson subproject.
meson.override_dependency('tasuki-core', core_dep)
meson.override_dependency('tasuki-console', console_dep)
if 'net' in features
  meson.override_dependency('tasuki-network', network_dep)
endif
if platform in ['host', 'fake']
  meson.override_dependency('tasuki-fake', fake_dep)
  if platform == 'host'
    meson.override_dependency('tasuki-host', host_dep)
  endif
else
  meson.override_dependency('tasuki-' + platform, get_variable(platform + '_dep'))
endif
# Programming commands for an app's images. Tasuki's own build is for
# developing Tasuki (libraries, tests, ARM compile checks, the bootloader)
# and has none: anything that runs on a board is an app build
# (docs/spec/apps.md). tests/examples compiles the examples' sources as
# smoke tests.
if app_mode and firmware_images.length() > 0
  subdir('tools/programming')
endif
if memory_audit_images.length() > 0
  subdir('tools/memory')
endif
if app_mode
  # An app build compiles the app, not Tasuki's own checks.
elif is_stm32
  subdir('tests/arm')
elif get_option('tests')
  subdir('tests')
endif
