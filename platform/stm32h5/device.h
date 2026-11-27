#pragma once

// The selected H5 device's CMSIS header. stm32h5xx.h would also select it,
// but includes math.h, which freestanding C++ translation units reject.
#if defined(STM32H563xx)
#include "stm32h563xx.h"
#elif defined(STM32H503xx)
#include "stm32h503xx.h"
#else
#error "Define the STM32H5 device (STM32H563xx or STM32H503xx)"
#endif
