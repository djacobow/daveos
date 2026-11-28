exe = executable('test-stm32h5', 'stm32h5.cpp', '../../platform/stm32/families/stm32h5/platform.cpp',
  include_directories: include_directories('.'), dependencies: [core_dep, catch_dep],
  # platform/stm32/families/stm32h5/device.h includes the stand-in stm32h563xx.h here.
  cpp_args: ['-DSTM32H563xx', '-DDAVEOS_CMSIS_HEADER="stm32h563xx.h"'])
test('stm32h5', exe, suite: 'unit', timeout: 20)
