#include "platform/stm32/families/stm32h7/platform.h"

#include "stm32h755xx.h"

// Device definitions must precede the shared implementation.
#include "platform/stm32/detail/tim2_impl.hpp"

template class daveos::platform::detail::Stm32Tim2<
    daveos::platform::stm32h7::Platform>;
