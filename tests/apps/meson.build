# The host example apps as standalone projects (tests/apps/test_apps.py).
test('example-apps', python,
  args: ['-B', '-m', 'pytest', '-q', files('test_apps.py'), '--app-work', meson.current_build_dir()],
  suite: 'integration', timeout: 300)
