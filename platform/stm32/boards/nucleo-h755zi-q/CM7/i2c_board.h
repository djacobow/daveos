#pragma once

#include "board_config.h"
#include "platform/stm32/families/stm32h7/bus.h"

namespace board {
  using I2cBackend = tasuki::platform::stm32h7::I2cBus;
  using I2cCritical = tasuki::platform::stm32h7::BusCritical;
  using I2cRecoveryPins = tasuki::platform::stm32h7::I2cRecoveryPins;
}  // namespace board
