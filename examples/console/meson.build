# Console as a standalone Meson project: register the sources, then hand them and
# app.io.yaml to Tasuki, which builds the program (docs/design/apps.md).
# subprojects/tasuki is a symlink to this repository; in your own project it
# is a wrap pinned to a commit.
#
#   python3 tools/app.py setup build/console --app examples/console
#   meson compile -C build/console
#   ./build/console/subprojects/tasuki/apps/app/console
project('console', 'cpp', meson_version: '>=1.3',
  default_options: ['cpp_std=c++20', 'warning_level=3', 'buildtype=debug'])
meson.override_dependency('tasuki-app', declare_dependency(sources: files('console.cpp')))
subproject('tasuki', default_options: [
  'app_name=console',
  'app_description=' + meson.current_source_dir() / 'app.io.yaml',
])
