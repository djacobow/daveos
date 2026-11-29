# Storage as a standalone Meson project: register the sources, then hand them
# and app.io.yaml to Tasuki, which builds the firmware (docs/spec/apps.md).
# subprojects/tasuki is a symlink to this repository; in your own project it
# is a wrap pinned to a commit.
#
#   python3 tools/app.py setup build/storage --app examples/storage [--board nucleo-h755zi-q]
#   meson compile -C build/storage
#   meson compile -C build/storage flash-plan    # or flash, flash-openocd
project('storage', ['c', 'cpp'], meson_version: '>=1.3',
  default_options: ['cpp_std=c++20', 'cpp_eh=none', 'warning_level=3', 'buildtype=debug'])
meson.override_dependency('tasuki-app', declare_dependency(
  sources: files('appmain.cpp'), include_directories: include_directories('.')))
tasuki = subproject('tasuki', default_options: [
  'app_name=storage',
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
foreach name, command : tasuki.get_variable('programming_commands')
  run_target(name, command: command)
endforeach
