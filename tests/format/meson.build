exe = executable('test-format', 'format.cpp', dependencies: test_support_dep)
test('format', exe, suite: 'unit', timeout: 20)

# Bad format strings are compile errors; a valid one compiles (the control).
cpp = meson.get_compiler('cpp')
format_prelude = '#include "core/format/format.hpp"\nvoid f() { char t[16]; '
if not cpp.compiles(format_prelude + '(void)daveos::core::format_to(t, "{} {x}", 1, 2u); }',
    dependencies: core_dep, args: ['-std=c++20'], name: 'accept valid format')
  error('A valid format string did not compile')
endif
foreach body : [
  '(void)daveos::core::format_to(t, "{} {}", 1);',
  '(void)daveos::core::format_to(t, "{}", 1, 2);',
  '(void)daveos::core::format_to(t, "{x}", "text");',
  '(void)daveos::core::format_to(t, "{q}", 1);',
  '(void)daveos::core::format_to(t, "{", 1);',
  '(void)daveos::core::format_to(t, "}", 1);',
  'double d = 1; (void)daveos::core::format_to(t, "{}", d);',
]
  if cpp.compiles(format_prelude + body + ' }', dependencies: core_dep, args: ['-std=c++20'],
      name: 'reject bad format')
    error('A bad format string unexpectedly compiled: ' + body)
  endif
endforeach
