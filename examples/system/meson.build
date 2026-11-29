# System as a standalone Meson project: register the sources, then hand them and
# app.io.yaml to Tasuki, which builds the program (docs/design/apps.md).
# subprojects/tasuki is a symlink to this repository; in your own project it
# is a wrap pinned to a commit.
#
#   python3 tools/app.py setup build/system --app examples/system
#   meson compile -C build/system
#   ./build/system/subprojects/tasuki/apps/app/system
project('system', 'cpp', meson_version: '>=1.3',
  default_options: ['cpp_std=c++20', 'warning_level=3', 'buildtype=debug'])
meson.override_dependency('tasuki-app', declare_dependency(sources: files('system.cpp')))
subproject('tasuki', default_options: [
  'app_name=system',
  'app_description=' + meson.current_source_dir() / 'app.io.yaml',
])
