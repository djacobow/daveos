#pragma once

// The chip descriptions in targets/chips carry the MCU IO bindings (pins and
// instances) for chips on this platform.

#include "platform/detail/stm32_tim2.hpp"

namespace daveos::platform::stm32g0 {


  // Single-core TIM2 adapter (TIM2 is 32-bit on the G0B1); see
  // detail::Stm32Tim2 for the peripheral contract.
  class Platform final : public detail::Stm32Tim2<Platform> {};


}  // namespace daveos::platform::stm32g0
