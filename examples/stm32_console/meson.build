# Meson selects optional members; Console supplies registration and shutdown.
component_deps = [stm32_console_dep, stm32_nucleo_dep]
application_linker = board_linker_script
application_link_args = []
if get_option('bootloader')
  component_deps = [stm32_console_dep, stm32_nucleo_sources_dep, boot_layout_dep]
  application_linker = boot_layout[2]
  application_link_args = ['-T' + boot_layout_directory / 'slot_a.ld']
endif
# One entry per component, in declaration order (later members may refer to
# earlier ones). Components come from the top-level feature list, plus boot
# for -Dbootloader=true and ota-net when both ota and net are selected.
# Fields: deps (dependency variable names, resolved only when selected),
# sources, include, members, modules, consoles, and one-line calls for the
# composition's early/failure/stop hooks. Behavior belongs in the C++ types.
sd_dma = 'sd-dma' in features
file_ota = 'ota' in features and 'fatfs' in features
components = {
  # gen::Io comes from app.io.yaml (io.hpp). Its `io` runtime initializes and
  # recovers the buses the selected devices use, and provides io tree/stats/
  # scan/reset; it registers before any module using those buses.
  'io': {
    'deps': ['drivers_dep', 'io_dep'], 'include': ['io.hpp'],
    'members': ['gen::Io io{platform};'],
    'modules': ['io.runtime'],
    'stop': ['io.runtime.shutdown();'],
  },
  # One console over every byte-stream port the description gives it
  # (app.io.yaml `console`: USART3, USB, TCP 1000, each with its feature).
  'console': {
    'include': ['console/console.hpp'],
    'members': ['daveos::console::Console<Event, Platform, std::tuple_size_v<decltype(gen::Io::console_ports)>> terminal{platform, io.console_ports};'],
    'consoles': ['terminal'],
  },
  # I2C1 users: IRQ routing and the I2cBus alias. Bus commands are `io
  # scan/reset/stats` from the io runtime.
  'i2c-bus': {
    'sources': ['irqs/i2c.cpp'],
    'include': ['i2c_probe.hpp'],
  },
  # Bench hardware from the fixture (targets/fixtures), keyed by its facts. The
  # MCP3425 is a gen::Io member read through the probe_V signal (`io read
  # probe_V`), so it needs no component of its own.
  'mcp3425': {},
  'ssd1306': {
    'include': ['display.hpp', 'debug_display.hpp'],
    'deps': ['util_dep'],
    'members': ['Display display{io.i2c1, I2cBus::device<gen::kOledBus>(io.i2c1)};',
                'DebugDisplay debug_display{platform, display, daveos::build::kApplicationVersion, {nullptr, DebugDisplayLine}};'],
    'modules': ['display', 'debug_display'],
  },
  'nca9555': {
    'sources': ['irqs/i2c4.cpp'],
    'include': ['expander.hpp'],
    'members': ['Expander exp{platform, io.exp0};'],
    'modules': ['exp'],
  },
  'line-loopback': {
    'include': ['wire.hpp'],
    'members': ['Wire wire{io.wire0};'],
    'modules': ['wire'],
  },
  # Remote bus: the generated nodes need no component; the H563 adds a
  # display module for the H755's panel (named `display`, so not combined
  # with a local ssd1306 on the same board).
  'remote-bus': board == 'nucleo-h563zi' ? {
    'include': ['remote_display.hpp'],
    'members': ['RemoteDisplay remote_display{io.h755, gen::Io::H755::device<gen::kRoledBus>(io.h755)};'],
    'modules': ['remote_display'],
  } : {},
  'sd': {
    'deps': ['hal_dep'],
    'sources': ['irqs/sd.cpp'] + (sd_dma ? ['irqs/sd_dma_' + platform + '.cpp'] : []),
    'include': ['sd_probe.hpp'],
    'members': ['SdProbe sd{platform, ' + (sd_dma ? 'true' : 'false') + '};'],
    'modules': ['sd'],
  },
  'fatfs': {
    'deps': ['storage_dep'], 'include': ['storage/module.hpp'],
    'members': ['daveos::storage::Module<Event> filesystem{sd.block_device()};'],
    'modules': ['filesystem'],
  },
  'health': {
    'deps': ['util_dep'],
    'sources': platform == 'stm32h5' ? ['../../platform/stm32h5/iwdg_handler.S'] : [],
    'include': ['platform/stm32/console/health.hpp', 'util/version_stamp.h'],
    'members': ['stm32::Health<Event> health{platform, daveos::build::kApplicationVersion};'],
    'modules': ['health'],
    'early': (get_option('bootloader') ? ['boot.attach(health);'] : [])
             + ['health.early(scheduler);'],
    'failure': ['health.initialization_failed(status, module);'],
  },
  'boot': {
    'include': ['boot.hpp'], 'members': ['Boot boot{platform};'],
    'modules': ['boot'],
  },
  'otp-emulator': {
    'deps': ['otp_dep'], 'include': ['otp.hpp'], 'members': ['Otp otp{platform};'],
    'modules': ['otp.module'],
  },
  'otp-h563': {
    'deps': ['otp_dep'], 'include': ['otp_hardware.hpp'],
    'members': ['HardwareOtp otp{platform, '
                + (get_option('otp_programming') ? 'true' : 'false') + '};'],
    'modules': ['otp.module', 'otp'],
  },
  'ota': {
    'deps': ['update_dep'], 'include': ['ota.hpp'],
    'members': [file_ota ? 'Ota<true> ota{platform, filesystem.read_file()};'
                         : 'Ota<> ota{platform};'],
    'modules': ['ota.module'],
  },
  'net': {
    'include': ['platform/stm32/console/network.hpp'],
    'members': ['stm32::Network<Event> network{platform};'],
    'modules': ['network.module'], 'stop': ['network.stop();'],
  },
  'ota-net': {
    'deps': ['network_update_dep'], 'include': ['ota_network.hpp'],
    'members': ['OtaNetwork ota_network{platform, network.service, ota};'],
    'stop': ['ota_network.stop();'],
  },
  'file-transfer': {
    'deps': ['storage_dep', 'network_dep'],
    'include': ['net/file_transfer.hpp'],
    'members': ['daveos::net::FileTransferModule<Platform, Event> files{platform, network.service, filesystem.file_access()};'],
    'modules': ['files'],
  },
  # The uart, usb and tcp features select the console's ports in the
  # description (gen::Io members); only the UART sources are linked here.
  'tcp': {},
  'uart': {'deps': ['stm32_uart_console_dep']},
  'usb': {},
}
component_order = ['io', 'console', 'i2c-bus', 'mcp3425', 'ssd1306', 'nca9555', 'line-loopback', 'remote-bus', 'sd', 'fatfs', 'health', 'boot', 'otp-emulator',
                   'otp-h563', 'ota', 'net', 'ota-net', 'file-transfer', 'tcp', 'uart', 'usb']
selected = features + (get_option('bootloader') ? ['boot'] : [])
# Fixture facts that have components (the bench's expander, loopback wire).
foreach fact : fixture_has
  if fact in ['mcp3425', 'nca9555', 'line-loopback']
    selected += fact
  endif
endforeach
selected += ('mcp3425' in selected or 'ssd1306' in features) ? ['i2c-bus'] : []
selected += ['io', 'console']  # board signals and the console exist on every build
selected += 'ota' in features and 'net' in features ? ['ota-net'] : []

component_includes = []
component_members = []
component_consoles = []
component_modules = []
component_stop = []
component_early = []
component_failure = []
component_sources = []
foreach name : component_order
  if name not in selected
    continue
  endif
  entry = components[name]
  foreach dep : entry.get('deps', [])
    component_deps += get_variable(dep)
  endforeach
  component_sources += files(entry.get('sources', []))
  foreach header : entry.get('include', [])
    component_includes += '#include "' + header + '"'
  endforeach
  foreach member : entry.get('members', [])
    component_members += '    ' + member
  endforeach
  foreach module : entry.get('modules', [])
    component_modules += ', ' + module
  endforeach
  component_consoles += entry.get('consoles', [])
  foreach call : entry.get('early', [])
    component_early += '      ' + call
  endforeach
  foreach call : entry.get('failure', [])
    component_failure += '      ' + call
  endforeach
  # Stop in reverse declaration order.
  foreach call : entry.get('stop', [])
    component_stop = ['      ' + call] + component_stop
  endforeach
endforeach
composition = configuration_data()
composition.set('INCLUDES', '\n'.join(component_includes))
composition.set('MEMBERS', '\n'.join(component_members))
composition.set('CONSOLES', ', '.join(component_consoles))
composition.set('MODULES', ''.join(component_modules))
composition.set('STOP', '\n'.join(component_stop))
composition.set('EARLY', '\n'.join(component_early))
composition.set('FAILURE', '\n'.join(component_failure))
configure_file(input: 'composition.hpp.in', output: 'composition.hpp', configuration: composition)

# Record what this firmware contains beside it, for reproducing hardware runs.
build_config = configuration_data()
build_config.set('BOARD', board)
build_config.set('BOOTLOADER', get_option('bootloader') ? 'true' : 'false')
build_config.set('LOGGING', get_option('logging') ? 'true' : 'false')
build_config.set('FEATURES',
  features.length() > 0 ? '"' + '", "'.join(features) + '"' : '')
build_config.set('FIXTURE', fixture)
build_config.set('FIXTURE_HAS',
  fixture_has.length() > 0 ? '"' + '", "'.join(fixture_has) + '"' : '')
configure_file(input: 'build-config.json.in', output: 'build-config.json',
  configuration: build_config)

# IO description check and generation (docs/spec/io.md): a bad description
# fails the build; io.hpp holds gen::Io. Outputs sit beside the firmware;
# io.svg needs Graphviz.
fs = import('fs')
# Binding directories: one list (lib/io/bindings.txt), including the chip
# descriptions (targets/chips) that carry the MCU bindings.
io_binding_dirs = []
foreach line : fs.read(meson.project_source_root() / 'lib/io/bindings.txt').strip().split('\n')
  if line.strip() != '' and not line.startswith('#')
    io_binding_dirs += meson.project_source_root() / line.strip()
  endif
endforeach
# i2c-bitbang selects an overlay that replaces I2C1's provider in the graph.
io_description = 'i2c-bitbang' in features ? 'bitbang.io.yaml' : 'app.io.yaml'
io_outputs = custom_target('io-check',
  input: [io_description, 'io.lock'],
  output: ['io_report.txt', 'io.dot', 'io.mmd', 'io.hpp', 'io.json'],
  depfile: 'io.d',
  command: [python, files('../../tools/io_check.py'), 'check', '@INPUT0@',
    '--bindings', io_binding_dirs,
    '--set', 'board=' + board, '--set', 'features=' + ','.join(features),
    fixture_io.length() > 0 ? ['--include', fixture_io[0]] : [],
    '--lock', '@INPUT1@', '--report', '@OUTPUT0@', '--dot', '@OUTPUT1@',
    '--mermaid', '@OUTPUT2@', '--cpp', '@OUTPUT3@', '--json', '@OUTPUT4@',
    '--namespace', 'app',
    '--depfile', '@DEPFILE@'],
  build_by_default: true)
graphviz = find_program('dot', required: false)
if graphviz.found()
  custom_target('io-svg', input: io_outputs[1], output: 'io.svg',
    command: [graphviz, '-Tsvg', '@INPUT@', '-o', '@OUTPUT@'], build_by_default: true)
endif

firmware = executable('stm32-console', ['appmain.cpp', io_outputs[3]] + component_sources,
  dependencies: component_deps, name_suffix: 'elf',
  # libstdc++ assertion reporting pulls in allocating stdio on this toolchain.
  override_options: ['b_ndebug=true'],
  include_directories: include_directories('.'),
  c_args: board_args,
  # ST's device headers include math.h; allow it for the application, while
  # the core compile check uses the same header mode for C++20 <chrono>.
  cpp_args: board_args + ['-D_GLIBCXX_NO_ASSERTIONS', '-fno-freestanding',
                         '-fno-rtti', '-fstack-usage'],
  link_args: application_link_args + [
             '-Wl,--print-memory-usage',
             '-Wl,-Map=' + meson.current_build_dir() / 'stm32-console.map'],
  link_depends: application_linker)
foreach output_format : [['hex', 'ihex'], ['bin', 'binary']]
  converted = custom_target('stm32-console-' + output_format[0],
    input: firmware, output: 'stm32-console.' + output_format[0],
    command: [objcopy, '-O', output_format[1], '@INPUT@', '@OUTPUT@'],
    build_by_default: true)
  if output_format[0] == 'bin'
    application_binary = converted
  endif
endforeach
if get_option('bootloader')
  slot_b_dependencies = []
  foreach dep : component_deps
    slot_b_dependencies += dep.partial_dependency(links: true, link_args: true)
  endforeach
  slot_b = executable('stm32-console-b',
    objects: firmware.extract_all_objects(recursive: false),
    dependencies: slot_b_dependencies, name_suffix: 'elf',
    link_args: ['-T' + boot_layout_directory / 'slot_b.ld',
      '-Wl,--print-memory-usage',
      '-Wl,-Map=' + meson.current_build_dir() / 'stm32-console-b.map'],
    link_depends: boot_layout[3])
  slot_b_binary = custom_target('stm32-console-b-bin', input: slot_b,
    output: 'stm32-console-b.bin', command: [objcopy, '-O', 'binary', '@INPUT@', '@OUTPUT@'],
    build_by_default: true)
  custom_target('application-package',
    input: [application_binary, slot_b_binary, boot_layout[4], version_header[1]],
    output: 'application.ota',
    command: [python, files('../../tools/package.py'), '--a', '@INPUT0@', '--b', '@INPUT1@',
      '--layout', '@INPUT2@', '--version', '@INPUT3@', '--output', '@OUTPUT@'],
    build_by_default: true)
  factory_inputs = [boot_binary, application_binary, boot_layout[4], version_header[1]]
  factory_args = []
  if board == 'nucleo-h755zi-q'
    factory_inputs += m4_binary
    factory_args = ['--m4', '@INPUT4@']
  endif
  factory_image = custom_target('factory-image',
    input: factory_inputs,
    output: 'factory.hex',
    command: [python, files('../../tools/factory.py'), '--bootloader', '@INPUT0@',
      '--application', '@INPUT1@', '--layout', '@INPUT2@', '--version', '@INPUT3@',
      '--output', '@OUTPUT@'] + factory_args, build_by_default: true,
    depends: boot_size_check)
  firmware_images += [factory_image]
else
  firmware_images += [firmware]
endif

memory_audit_images += [firmware]
if get_option('bootloader')
  memory_audit_images += [slot_b]
endif
