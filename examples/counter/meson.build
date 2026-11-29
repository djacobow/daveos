# Counter as a standalone Meson project (docs/spec/apps.md). Tasuki builds
# the program from main.cpp; the project's own test, of the same module on
# Tasuki's fake-time platform, is an ordinary Meson test defined here.
# subprojects/tasuki is a symlink to this repository; in your own project it
# is a wrap pinned to a commit.
#
#   python3 tools/app.py setup build/counter --app examples/counter
#   meson compile -C build/counter
#   meson test -C build/counter
#   ./build/counter/counter
project('counter', 'cpp', meson_version: '>=1.10',
  default_options: ['cpp_std=c++20', 'warning_level=3', 'buildtype=debug'])
meson.override_dependency('tasuki-app', declare_dependency(sources: files('main.cpp'),
  include_directories: include_directories('.')))
tasuki = subproject('tasuki', default_options: [
  'app_name=' + meson.project_name(),
  'app_description=' + meson.current_source_dir() / 'app.io.yaml',
])
# The images (or program) also at the top of this build directory.
foreach image : tasuki.get_variable('app_images')
  custom_target(input: image, output: '@PLAINNAME@',
    command: tasuki.get_variable('app_image_copy'), build_by_default: true)
endforeach
# build-config.json: what was built, and every artifact's path.
configure_file(input: tasuki.get_variable('app_build_config'),
  output: 'build-config.json', copy: true)
test('counter', executable('counter-test', 'counter_test.cpp',
  dependencies: dependency('tasuki-fake')))
