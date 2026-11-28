# Counter as a standalone Meson project (docs/design/apps.md). DaveOS builds
# the program from main.cpp; the project's own test, of the same module on
# DaveOS's fake-time platform, is an ordinary Meson test defined here.
# subprojects/daveos is a symlink to this repository; in your own project it
# is a wrap pinned to a commit.
#
#   python3 tools/app.py setup build/counter --app examples/counter
#   meson compile -C build/counter
#   meson test -C build/counter
#   ./build/counter/subprojects/daveos/apps/app/counter
project('counter', 'cpp', meson_version: '>=1.3',
  default_options: ['cpp_std=c++20', 'warning_level=3', 'buildtype=debug'])
meson.override_dependency('daveos-app', declare_dependency(sources: files('main.cpp'),
  include_directories: include_directories('.')))
subproject('daveos', default_options: [
  'app_name=counter',
  'app_description=' + meson.current_source_dir() / 'app.io.yaml',
])
test('counter', executable('counter-test', 'counter_test.cpp',
  dependencies: dependency('daveos-fake')))
