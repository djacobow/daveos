# The host examples (examples/hello, console, system) are apps with their own
# Meson projects (docs/spec/apps.md). Tasuki's own build compiles the same
# sources as smoke tests, on the fake and host platforms, so they run with the
# sanitizer builds too.
example_platforms = {'fake': fake_dep}
if platform == 'host'
  example_platforms += {'host': host_dep}
  exe = executable('console-host', '../../examples/console/console.cpp', dependencies: host_dep)
  test('console-host', python, args: ['-B', '-m', 'pytest', '-q', files('../host/test_console.py'),
    '--test-binary', exe.full_path(), '--test-logging', get_option('logging') ? 'enabled' : 'disabled'],
    suite: 'smoke', timeout: 15, depends: exe)
endif
# hello is tutorial 1's program exactly (tests/docs checks), so it is host only.
if platform == 'host'
  exe = executable('hello-host', '../../examples/hello/hello.cpp', dependencies: host_dep)
  test('hello-host', exe, suite: 'smoke', timeout: 10)
endif
foreach example : ['system']
  foreach adapter, dep : example_platforms
    exe = executable(example + '-' + adapter, '../../examples' / example / example + '.cpp',
      cpp_args: adapter == 'fake' ? ['-DTASUKI_FAKE'] : [], dependencies: dep)
    test(example + '-' + adapter, exe, suite: 'smoke', timeout: 10)
  endforeach
endforeach
