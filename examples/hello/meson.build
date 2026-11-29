# Hello as a standalone Meson project: register the sources, then hand them and
# app.io.yaml to Tasuki, which builds the program (docs/design/apps.md).
# subprojects/tasuki is a symlink to this repository; in your own project it
# is a wrap pinned to a commit.
#
#   python3 tools/app.py setup build/hello --app examples/hello
#   meson compile -C build/hello
#   ./build/hello/subprojects/tasuki/apps/app/hello
project('hello', 'cpp', meson_version: '>=1.3',
  default_options: ['cpp_std=c++20', 'warning_level=3', 'buildtype=debug'])
meson.override_dependency('tasuki-app', declare_dependency(sources: files('hello.cpp')))
subproject('tasuki', default_options: [
  'app_name=hello',
  'app_description=' + meson.current_source_dir() / 'app.io.yaml',
])
