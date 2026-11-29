#pragma once

// The selected H5 device's CMSIS header. The build names it from the chip
// description (targets/chips: STM32H533xx -> stm32h533xx.h). stm32h5xx.h
// would also select it, but includes math.h, which freestanding C++
// translation units reject.
#if defined(TASUKI_CMSIS_HEADER)
// cppcheck cannot expand a computed include; the build always defines it.
// cppcheck-suppress syntaxError
#include TASUKI_CMSIS_HEADER
#else
// cppcheck-suppress preprocessorErrorDirective
#error "Define TASUKI_CMSIS_HEADER (the build does, from the chip description)"
#endif
