#include "platform/stm32/families/stm32g0/platform.h"

#include "platform/stm32/families/stm32g0/device.h"

// Device definitions must precede the shared implementation.
#include "platform/stm32/detail/tim2_impl.hpp"

template class daveos::platform::detail::Stm32Tim2<
    daveos::platform::stm32g0::Platform>;
