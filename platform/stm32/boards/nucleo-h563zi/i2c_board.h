#pragma once

#include "board_config.h"
#include "platform/stm32/families/stm32h5/bus.h"

namespace board {
  using I2cBackend = tasuki::platform::stm32h5::I2cBus;
  using I2cCritical = tasuki::platform::stm32h5::BusCritical;
  using I2cRecoveryPins = tasuki::platform::stm32h5::I2cRecoveryPins;
}  // namespace board
