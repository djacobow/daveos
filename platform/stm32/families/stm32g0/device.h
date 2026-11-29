#pragma once

// The selected G0 device's CMSIS header. The build names it from the chip
// description (targets/chips: STM32G0B1xx -> stm32g0b1xx.h), as on the H5.
#if defined(TASUKI_CMSIS_HEADER)
// cppcheck cannot expand a computed include; the build always defines it.
// cppcheck-suppress syntaxError
#include TASUKI_CMSIS_HEADER
#else
// cppcheck-suppress preprocessorErrorDirective
#error "Define TASUKI_CMSIS_HEADER (the build does, from the chip description)"
#endif
