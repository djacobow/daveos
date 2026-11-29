#include "platform/stm32/families/stm32g0/platform.h"

#include "platform/stm32/families/stm32g0/device.h"

// Device definitions must precede the shared implementation.
#include "platform/stm32/detail/tim2_impl.hpp"

template class tasuki::platform::detail::Stm32Tim2<
    tasuki::platform::stm32g0::Platform>;
