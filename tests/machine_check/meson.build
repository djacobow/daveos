machine_check_test = executable('test-machine-check', 'machine_check.cpp',
  dependencies: test_support_dep)
test('machine-check', machine_check_test, suite: 'unit')
test('machine-check-image', python,
  args: ['-B', '-m', 'pytest', '-q', files('test_image.py')], suite: 'unit')
