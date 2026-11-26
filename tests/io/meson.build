# Generate gen::Io from a host description (the fake provider's binding is in
# fake_bus.hpp), then compile and run it with the runtime tests.
io_test_header = custom_target('io-test-header',
  input: 'app.io.yaml',
  output: 'io.hpp',
  depfile: 'io.d',
  command: [python, meson.project_source_root() / 'tools/io_check.py', 'check', '@INPUT@',
    '--bindings', meson.current_source_dir(),
    meson.project_source_root() / 'tests/io_check/fixtures',
    meson.project_source_root() / 'lib/drivers',
    '--cpp', '@OUTPUT@', '--namespace', 'testing_io', '--depfile', '@DEPFILE@'])
exe = executable('test-io', ['runtime.cpp', io_test_header],
  include_directories: include_directories('.'),
  dependencies: [test_support_dep, io_dep, drivers_dep])
test('io', exe, suite: 'unit', timeout: 20)
