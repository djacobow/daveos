#pragma once

// The chip descriptions in targets/chips carry the MCU IO bindings (pins and
// instances) for chips on this platform.

#include "platform/stm32/detail/tim2.hpp"

namespace daveos::platform::stm32h5 {


  // Single-core TIM2 adapter; see detail::Stm32Tim2 for the peripheral
  // contract.
  class Platform final : public detail::Stm32Tim2<Platform> {};


}  // namespace daveos::platform::stm32h5
