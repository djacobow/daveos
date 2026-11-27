# Board startup/peripheral support is a source dependency: it compiles in the
# consumer, whose appmain.h/appmain() supply the application entry point.
objcopy = find_program('objcopy')
# target.hpp: the board's LEDs, button and names from targets/ (board_config.h).
configure_file(output: 'target.hpp',
  command: [python, meson.project_source_root() / 'tools/target.py', 'header',
            '--board', board, '--output', '@OUTPUT@'])
subdir(board)
stm32_nucleo_sources_dep = declare_dependency(sources: board_sources,
  include_directories: [board_includes, include_directories('.')], dependencies: firmware_deps + [stm32_memory_dep],
  compile_args: board_args + cpu_flags + ['-U_GLIBCXX_ASSERTIONS', '-D_GLIBCXX_NO_ASSERTIONS'],
  link_args: cpu_flags + ['--specs=nosys.specs',
                         '-Wl,--gc-sections'])
stm32_nucleo_dep = declare_dependency(dependencies: stm32_nucleo_sources_dep,
  link_args: ['-T' + board_linker_path])
stm32_nucleo_linker_script = board_linker_script
stm32_nucleo_aux_images = firmware_images
meson.override_dependency('daveos-nucleo', stm32_nucleo_dep)
meson.override_dependency('daveos-stm32-console', stm32_console_dep)
meson.override_dependency('daveos-stm32-uart', stm32_uart_console_dep)
if 'usb' in features
  meson.override_dependency('daveos-stm32-usb', stm32_usb_console_dep)
endif
