# Builds an application for its own Meson project (docs/design/apps.md). The
# app registers its sources (and include directory) as the dependency
# `daveos-app`, then calls subproject('daveos', default_options: [...]) with
# its name and description (app.io.yaml); meson.build has already resolved the
# description's target into board, fixture and features.
#
# Meson's sandbox stops a subproject from naming the app's files in files() or
# a target's input:, so sources arrive as a dependency (compiled here, in the
# firmware) and the description is passed to the IO checker as a path, with
# the checker's depfile tracking it.
#
# This is the firmware recipe every app shares: check the IO description and
# generate io.hpp, compile the app against the board with the components its
# features need, and produce the images, programming targets and memory
# report (the last two through firmware_images and memory_audit_images).
app_name = get_option('app_name')
if app_name == ''
  error('An app build needs app_name')
endif
app_directory = fs.parent(app_description)
fs.read(app_description)  # reconfigure when the description changes
app_has_devices = target.get('app_devices', ['0'])[0] != '0'
app_user_deps = [dependency('daveos-app')]
foreach name : get_option('app_dependencies')
  app_user_deps += dependency(name)
endforeach

# A host or fake-time app: the app's sources against the core, console and
# platform libraries. No images or programming targets.
if not is_stm32
  if app_has_devices
    error('Host app descriptions cannot list devices yet (docs/design/apps.md)')
  endif
  app_platform_dep = platform == 'host' ? host_dep : fake_dep
  app_firmware = executable(app_name, dependencies: app_user_deps
    + [core_dep, console_dep, app_platform_dep])
  subdir_done()
endif

# Components by feature. Step 1 covers the consoles; the rest of the full
# example's component table moves here in later steps.
supported = ['uart', 'usb', 'sd', 'fatfs']
unsupported = []
foreach name : features
  if name not in supported
    unsupported += name
  endif
endforeach
if unsupported.length() > 0
  error('App builds do not support feature(s) ' + ', '.join(unsupported) + ' yet '
        + '(docs/design/apps.md); supported: ' + ', '.join(supported))
endif
app_deps = app_user_deps + [stm32_console_dep, stm32_nucleo_dep, drivers_dep, io_dep]
if 'uart' in features
  app_deps += stm32_uart_console_dep
endif
if 'sd' in features
  app_deps += hal_dep        # stm32::SdCard and storage::sd::Session
endif
if 'fatfs' in features
  app_deps += storage_dep    # storage::Module (fs commands)
endif

# The IO description: the app's own, plus the board's and the fixture's.
app_binding_dirs = []
foreach line : fs.read(meson.project_source_root() / 'lib/io/bindings.txt').strip().split('\n')
  if line.strip() != '' and not line.startswith('#')
    app_binding_dirs += meson.project_source_root() / line.strip()
  endif
endforeach
app_io_args = ['--include', target['board_io'][0]]
if fixture_io.length() > 0
  app_io_args += ['--include', fixture_io[0]]
endif
app_lock = app_directory / 'io.lock'
if fs.is_file(app_lock)
  app_io_args += ['--lock', app_lock]
endif
app_io = custom_target('app-io-check',
  output: ['io_report.txt', 'io.hpp', 'io.json'],
  depfile: 'io.d',
  command: [python, meson.project_source_root() / 'tools/io_check.py', 'check', app_description,
    '--bindings', app_binding_dirs,
    '--set', 'board=' + board, '--set', 'features=' + ','.join(features)] + app_io_args + [
    '--report', '@OUTPUT0@', '--cpp', '@OUTPUT1@', '--json', '@OUTPUT2@',
    '--namespace', 'app', '--depfile', '@DEPFILE@'],
  build_by_default: true)

app_firmware = executable(app_name, app_io[1],
  dependencies: app_deps, name_suffix: 'elf',
  # libstdc++ assertion reporting pulls in allocating stdio on this toolchain.
  override_options: ['b_ndebug=true'],
  c_args: board_args,
  cpp_args: board_args + ['-D_GLIBCXX_NO_ASSERTIONS', '-fno-freestanding', '-fno-rtti'],
  link_args: ['-Wl,--print-memory-usage',
              '-Wl,-Map=' + meson.current_build_dir() / app_name + '.map'],
  link_depends: board_linker_script)
foreach output_format : [['hex', 'ihex'], ['bin', 'binary']]
  custom_target(app_name + '-' + output_format[0],
    input: app_firmware, output: app_name + '.' + output_format[0],
    command: [objcopy, '-O', output_format[1], '@INPUT@', '@OUTPUT@'],
    build_by_default: true)
endforeach
firmware_images += [app_firmware]
memory_audit_images += [app_firmware]
