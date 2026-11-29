#pragma once

#include <cstdint>

#include "core/enum/enum.h"

namespace tasuki::hal {

  // Values are stable (the remote-bus protocol carries them). unavailable:
  // the provider is not ready or its link is down. uncertain: a write may or
  // may not have reached the device (a remote link lost after sending);
  // drivers must not blindly replay such a transaction.

#define TASUKI_HAL_STATUS_VALUES(X) \
  X(ok)                             \
  X(busy)                           \
  X(invalid_argument)               \
  X(unsupported_buffer)             \
  X(not_initialized)                \
  X(initialization_failed)          \
  X(timeout)                        \
  X(timer_error)                    \
  X(nack)                           \
  X(arbitration_lost)               \
  X(hardware_error)                 \
  X(response_mismatch)              \
  X(faulted)                        \
  X(aborted)                        \
  X(unavailable)                    \
  X(uncertain)
  TASUKI_ENUM(Status, std::uint8_t, TASUKI_HAL_STATUS_VALUES)
#undef TASUKI_HAL_STATUS_VALUES


}  // namespace tasuki::hal
