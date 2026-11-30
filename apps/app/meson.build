# Builds an application for its own Meson project (docs/spec/apps.md). The
# app registers its sources (and include directory) as the dependency
# `tasuki-app`, then calls subproject('tasuki', default_options: [...]) with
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
app_user_deps = [dependency('tasuki-app')]
# The app's project copies app_images to the top of its build directory with
# this command, and app_build_config (build-config.json, manifest/) with
# configure_file(copy: true) (docs/spec/apps.md#the-shape-of-an-app).
app_image_copy = [python, '-c', 'import shutil, sys; shutil.copy2(sys.argv[1], sys.argv[2])',
                  '@INPUT@', '@OUTPUT@']
foreach name : get_option('app_dependencies')
  app_user_deps += dependency(name)
endforeach

# A host or fake-time app: the app's sources against the core, console and
# platform libraries. No images or programming targets.
if not is_stm32
  if app_has_devices
    error('Host app descriptions cannot list devices yet (docs/spec/apps.md)')
  endif
  app_platform_dep = platform == 'host' ? host_dep : fake_dep
  app_firmware = executable(app_name, dependencies: app_user_deps
    + [core_dep, console_dep, app_platform_dep])
  app_images = [app_firmware]
  app_artifacts = {'firmware': app_firmware.full_path()}
  subdir('manifest')
  subdir_done()
endif

# Tasuki libraries by feature: what an app's code needs to link for each
# resolved feature (the composition of modules is the app's own). Features
# with no entry need only the board support every app gets.
app_feature_deps = {
  'uart': ['stm32_uart_console_dep'],
  'sd': ['hal_dep'],                       # stm32::SpiController, storage::sd::SpiCard
  'fatfs': ['storage_dep'],                # storage::Module (fs commands)
  'ssd1306': ['util_dep'],
  'health': ['util_dep'],
  'otp-emulator': ['otp_dep'],
  'otp': ['otp_dep'],
  'ota': ['update_dep'],
  'file-transfer': ['storage_dep', 'network_dep'],
}
app_deps = app_user_deps + [stm32_console_dep, drivers_dep, io_dep]
foreach name : features
  foreach dep : app_feature_deps.get(name, [])
    app_deps += get_variable(dep)
  endforeach
endforeach
if 'ota' in features and 'net' in features
  app_deps += network_update_dep
endif
app_sources = [] + (('health' in features and platform == 'stm32h5')
  ? files('../../platform/stm32/families/stm32h5/iwdg_handler.S') : [])
# With the bootloader, the image runs from slot A; slot B is linked from the
# same objects at its own address, and both go into the update package.
app_linker = board_linker_script
app_link_args = []
machine_check = 'machine-check' in features
machine_link_args = []
machine_link_depends = []
machine_cpp_args = []
linked_suffix = 'elf'
if machine_check
  machine_ram = get_option('machine_check_ram_bytes')
  if machine_ram % 4 != 0
    error('machine_check_ram_bytes must be a multiple of four bytes')
  endif
  machine_block = get_option('machine_check_flash_bytes').to_string()
  machine_guard = get_option('machine_check_stack_guard_bytes').to_string()
  machine_tables = get_option('bootloader') ? '2' : '1'
  linked_suffix = 'unsealed'
  machine_cpp_args = ['-DTASUKI_MACHINE_RAM_BYTES=' + machine_ram.to_string(),
                      '-DTASUKI_MACHINE_STACK_GUARD_BYTES=' + machine_guard,
                      '-DTASUKI_MACHINE_FLASH_BYTES=' + machine_block,
                      '-DTASUKI_MACHINE_TABLES=' + machine_tables]
  app_sources += files('../../platform/stm32/families/stm32h5/machine_check.cpp',
                       '../../platform/stm32/machine_check/cortex_m33.S')
  machine_script = '../../platform/stm32/machine_check/table.ld'
  machine_link_depends = files(machine_script)
  machine_link_args = ['-Wl,--defsym=tasuki_machine_block=' + machine_block,
                       '-Wl,--defsym=tasuki_machine_guard=' + machine_guard,
                       '-Wl,--defsym=tasuki_machine_tables=' + machine_tables,
                       '-T' + meson.current_source_dir() / machine_script]
  seal_command = [python, files('../../tools/machine_crc.py'), '--nm', find_program('nm'),
                  '--inputs', '@INPUT@', '--outputs', '@OUTPUT@']
endif
if get_option('bootloader')
  app_deps += [stm32_board_sources_dep, boot_layout_dep]
  app_linker = boot_layout[2]
  app_link_args = ['-T' + boot_layout_directory / 'slot_a.ld']
elif machine_check
  app_deps += stm32_board_sources_dep
  app_link_args = ['-T' + board_linker_path]
else
  app_deps += stm32_board_dep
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
  output: ['io_report.txt', 'io.hpp', 'io.json', 'io.dot', 'io.mmd'],
  depfile: 'io.d',
  command: [python, meson.project_source_root() / 'tools/io_check.py', 'check', app_description,
    '--bindings', app_binding_dirs,
    '--set', 'board=' + board, '--set', 'features=' + ','.join(features)] + app_io_args + [
    '--report', '@OUTPUT0@', '--cpp', '@OUTPUT1@', '--json', '@OUTPUT2@',
    '--dot', '@OUTPUT3@', '--mermaid', '@OUTPUT4@',
    '--namespace', 'app', '--depfile', '@DEPFILE@'],
  build_by_default: true)
app_graphviz = find_program('dot', required: false)
if app_graphviz.found()
  custom_target('app-io-svg', input: app_io[3], output: 'io.svg',
    command: [app_graphviz, '-Tsvg', '@INPUT@', '-o', '@OUTPUT@'], build_by_default: true)
endif

app_linked = executable(app_name, app_sources + [app_io[1]],
  dependencies: app_deps, name_suffix: linked_suffix,
  # libstdc++ assertion reporting pulls in allocating stdio on this toolchain.
  override_options: ['b_ndebug=true'],
  c_args: board_args,
  # TASUKI_OTP_PROGRAMMING: the explicit, board-altering otp_programming option.
  cpp_args: board_args + machine_cpp_args + ['-D_GLIBCXX_NO_ASSERTIONS', '-fno-freestanding', '-fno-rtti',
                          '-fstack-usage',
                          '-DTASUKI_OTP_PROGRAMMING=' + (get_option('otp_programming') ? '1' : '0')],
  link_args: app_link_args + machine_link_args + ['-Wl,--print-memory-usage',
              '-Wl,-Map=' + meson.current_build_dir() / app_name + '.map'],
  link_depends: [app_linker, machine_link_depends])
app_firmware = app_linked
if get_option('bootloader')
  slot_b_dependencies = []
  foreach dep : app_deps
    slot_b_dependencies += dep.partial_dependency(links: true, link_args: true)
  endforeach
  app_slot_b = executable(app_name + '-b',
    objects: app_linked.extract_all_objects(recursive: false),
    dependencies: slot_b_dependencies, name_suffix: linked_suffix,
    link_args: ['-T' + boot_layout_directory / 'slot_b.ld'] + machine_link_args + ['-Wl,--print-memory-usage',
      '-Wl,-Map=' + meson.current_build_dir() / app_name + '-b.map'],
    link_depends: [boot_layout[3], machine_link_depends])
endif
if machine_check
  inputs = [app_linked]
  outputs = [app_name + '.elf']
  if get_option('bootloader')
    inputs += app_slot_b
    outputs += app_name + '-b.elf'
  endif
  sealed = custom_target(app_name + '-sealed', input: inputs, output: outputs, command: seal_command)
  app_firmware = sealed[0]
  if get_option('bootloader')
    app_slot_b = sealed[1]
  endif
endif
# Every artifact a tool or test may need, by name: build-config.json records
# their paths, so nothing outside this recipe knows the build layout. The
# images among them are exported (app_images) for the app's project to copy
# to the top of its build directory (docs/spec/apps.md#what-tasuki-builds).
app_artifacts = {'firmware': app_firmware.full_path(),
                 'map': meson.current_build_dir() / app_name + '.map',
                 'version': version_header[1].full_path(),
                 'boot_version': boot_version_header[1].full_path()}
app_images = [app_firmware]
foreach output_format : [['hex', 'ihex'], ['bin', 'binary']]
  converted = custom_target(app_name + '-' + output_format[0],
    input: app_firmware, output: app_name + '.' + output_format[0],
    command: [objcopy, '-O', output_format[1], '@INPUT@', '@OUTPUT@'],
    build_by_default: true)
  if output_format[0] == 'bin'
    app_binary = converted
  endif
  app_artifacts += {output_format[0]: converted.full_path()}
  app_images += [converted]
endforeach
if board == 'nucleo-h755zi-q'
  app_artifacts += {'second_core': m4_firmware.full_path()}
endif
memory_audit_images += [app_firmware]

if get_option('bootloader')
  app_slot_b_binary = custom_target(app_name + '-b-bin', input: app_slot_b,
    output: app_name + '-b.bin', command: [objcopy, '-O', 'binary', '@INPUT@', '@OUTPUT@'],
    build_by_default: true)
  app_package = custom_target('application-package',
    input: [app_binary, app_slot_b_binary, boot_layout[4], version_header[1]],
    output: 'application.ota',
    command: [python, files('../../tools/package.py'), '--a', '@INPUT0@', '--b', '@INPUT1@',
      '--layout', '@INPUT2@', '--version', '@INPUT3@', '--output', '@OUTPUT@'],
    build_by_default: true)
  factory_inputs = [boot_binary, app_binary, boot_layout[4], version_header[1]]
  factory_args = []
  if board == 'nucleo-h755zi-q'
    factory_inputs += m4_binary
    factory_args = ['--m4', '@INPUT4@']
  endif
  app_factory = custom_target('factory-image', input: factory_inputs, output: 'factory.hex',
    command: [python, files('../../tools/factory.py'), '--bootloader', '@INPUT0@',
      '--application', '@INPUT1@', '--layout', '@INPUT2@', '--version', '@INPUT3@',
      '--output', '@OUTPUT@'] + factory_args, build_by_default: true,
    depends: boot_size_check)
  firmware_images += [app_factory]
  memory_audit_images += [app_slot_b]
  app_artifacts += {'slot_b': app_slot_b.full_path(), 'slot_b_bin': app_slot_b_binary.full_path(),
                    'slot_b_map': meson.current_build_dir() / app_name + '-b.map',
                    'package': app_package.full_path(), 'factory': app_factory.full_path(),
                    'bootloader': boot_firmware.full_path(),
                    'boot_layout': boot_layout[4].full_path()}
  app_images += [app_slot_b, app_slot_b_binary, app_package, app_factory]
else
  firmware_images += [app_firmware]
endif

subdir('manifest')
