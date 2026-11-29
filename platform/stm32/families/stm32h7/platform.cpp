#include "platform/stm32/families/stm32h7/platform.h"

#include "stm32h755xx.h"

// Device definitions must precede the shared implementation.
#include "platform/stm32/detail/tim2_impl.hpp"

template class tasuki::platform::detail::Stm32Tim2<
    tasuki::platform::stm32h7::Platform>;
