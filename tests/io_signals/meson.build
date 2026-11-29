# Signal-layer units, conversions and the conversions.yaml signature check.
io_signatures = custom_target('io-signatures',
  input: meson.project_source_root() / 'lib/io/conversions.yaml',
  output: 'signatures.hpp',
  command: [python, meson.project_source_root() / 'tools/io_check.py', 'signatures',
    '--out', '@OUTPUT@'],
  depend_files: [meson.project_source_root() / 'lib/io/convert.hpp',
    meson.project_source_root() / 'tools/tasuki_io/conversions.py'])
exe = executable('test-io-units', ['units.cpp', io_signatures],
  dependencies: [test_support_dep, io_dep])
test('io-units', exe, suite: 'unit', timeout: 20)
exe = executable('test-io-signals', 'signals.cpp', dependencies: [test_support_dep, io_dep])
test('io-signals', exe, suite: 'unit', timeout: 20)

# Dimension errors are compile errors in application code.
cpp = meson.get_compiler('cpp')
foreach body : [
  'units::Volts v = units::volts(1) + units::amperes(1);',
  'units::Ohms r = units::volts(1);',
  'units::Volts v = 1.0f;',
  'units::Volts v = units::volts(1) * units::amperes(1);',
  'float f = convert::Run<convert::Divider{}, convert::Divider{}>(1.0f);',
  'float f = convert::Run<convert::NtcBeta{}, convert::Divider{}>(1.0f);',
]
  if cpp.compiles('#include "io/convert.hpp"\nusing namespace tasuki::io;\nvoid f() { '
      + body + ' }', dependencies: io_dep, args: ['-std=c++20'],
      name: 'reject dimension error')
    error('Dimension error unexpectedly compiled: ' + body)
  endif
endforeach

# The handle type is the direction and the views: misuse does not compile.
signal_prelude = '''#include "io/signal.hpp"
using namespace tasuki::io;
struct Clock { tasuki::core::Time now() const { return 0; } };
void f(Signals<Clock>& s) { '''
foreach body : [
  's.write(InputRef<gpio::Level>{0}, gpio::Level::high);',
  's.write(OutputRef<bool>{0}, gpio::Level::high);',
  '(void)s.read_volts(InputRef<std::int32_t, views::raw>{0});',
  '(void)s.read_back(OutputRef<bool>{0});',
  '(void)s.read_level(InputRef<gpio::Level>{0});',
  '(void)s.set_mode(OutputRef<bool>{0}, Mode::in);',
  'units::Ohms r = s.read(InputRef<units::Volts>{0}).last->value;',
]
  if cpp.compiles(signal_prelude + body + ' }', dependencies: io_dep, args: ['-std=c++20'],
      name: 'reject signal misuse')
    error('Signal misuse unexpectedly compiled: ' + body)
  endif
endforeach
if not cpp.compiles(signal_prelude + 's.write(OutputRef<bool>{0}, true); (void)s.read_volts('
    + 'InputRef<units::Volts, views::volts>{0}); }', dependencies: io_dep,
    args: ['-std=c++20'], name: 'accept signal use')
  error('Valid signal use does not compile')
endif
