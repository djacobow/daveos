# The remote bus end to end: both sides generated from descriptions, joined by
# a loopback network, plus the codec against the shared golden vectors.
remote_bindings = [meson.current_source_dir(), meson.project_source_root() / 'tests/io',
  meson.project_source_root() / 'lib/drivers', meson.project_source_root() / 'lib/io/remote',
  meson.project_source_root() / 'lib/net']
remote_headers = []
foreach side : ['server', 'client']
  remote_headers += custom_target('io-remote-' + side,
    input: side + '.io.yaml',
    output: side + '_io.hpp',
    depfile: side + '_io.d',
    command: [python, meson.project_source_root() / 'tools/io_check.py', 'check', '@INPUT@',
      '--bindings'] + remote_bindings + ['--cpp', '@OUTPUT@', '--namespace', side + '_side',
      '--depfile', '@DEPFILE@'])
endforeach
exe = executable('test-io-remote', ['remote.cpp'] + remote_headers,
  include_directories: include_directories('.', '../io'),
  cpp_args: ['-DVECTORS="' + meson.current_source_dir() / 'vectors.txt' + '"'],
  dependencies: [test_support_dep, io_dep, drivers_dep, util_dep])
test('io-remote', exe, suite: 'unit', timeout: 60)
