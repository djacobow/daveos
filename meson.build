project('daveos', 'cpp', version: '0.1.0', meson_version: '>=1.3',
  default_options: ['cpp_std=c++20', 'cpp_eh=none', 'warning_level=3', 'buildtype=debug'])

python = import('python').find_installation('python3')
fs = import('fs')
platform = get_option('platform')
board = get_option('board')

# Target descriptions (targets/, docs/design/targets.md) give the board's chip
# family, CPU flags and CMSIS device, and resolve the requested features
# against the board and its chip, or explain what cannot be built.
target_args = ['meson', '--platform', platform,
               '--features', ','.join(get_option('features'))]
if platform == 'stm32'
  target_args += ['--board', board]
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
  parts = line.split(' ')
  target += {parts[0]: target.get(parts[0], []) + [' '.join(parts.slice(1, parts.length()))]}
endforeach
foreach description : target['input']
  fs.read(description)  # reconfigure when a description changes
endforeach
platform = target['platform'][0]
features = target.get('feature', [])
# The selected test fixture: its IO additions and the facts components key on.
fixture = target.get('fixture', [''])[0]
fixture_io = target.get('fixture_io', [])
fixture_has = target.get('fixture_has', [])
is_stm32 = platform in ['stm32h5', 'stm32h7']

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
  # Apply to libraries too: GCC's assertion reporter pulls in allocating
  # exception/stdio machinery even with C++ exceptions disabled. Our explicit
  # validation and the existing C-assert policy are unchanged.
  add_project_arguments(['-U_GLIBCXX_ASSERTIONS', '-D_GLIBCXX_NO_ASSERTIONS'], language: 'cpp')
  add_project_link_arguments(cpu_flags, language: ['c', 'cpp'])
endif
if get_option('otp_programming') and 'otp-h563' not in features
  error('otp_programming requires the otp-h563 feature')
endif
message('Features: ' + (features.length() > 0 ? ', '.join(features) : 'none')
  + (fixture != '' ? '; fixture ' + fixture + ' (' + ', '.join(fixture_has) + ')' : ''))

subdir('tools')
subdir('lib')
firmware_images = []
memory_audit_images = []
subdir('platform')
if get_option('bootloader')
  if platform not in ['stm32h5', 'stm32h7'] or not get_option('examples')
    error('Bootloader requires STM32 and examples=true')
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
