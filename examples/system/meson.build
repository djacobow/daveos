# System as a standalone Meson project: register the sources, then hand them and
# app.io.yaml to Tasuki, which builds the program (docs/spec/apps.md).
# subprojects/tasuki is a symlink to this repository; in your own project it
# is a wrap pinned to a commit.
#
#   python3 tools/app.py setup build/system --app examples/system
#   meson compile -C build/system
#   ./build/system/system
project('system', 'cpp', meson_version: '>=1.10',
  default_options: ['cpp_std=c++20', 'warning_level=3', 'buildtype=debug'])
meson.override_dependency('tasuki-app', declare_dependency(sources: files('system.cpp')))
tasuki = subproject('tasuki', default_options: [
  'app_name=system',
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
