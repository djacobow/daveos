#pragma once

#include <cstddef>

#include "platform/fake/platform.h"

namespace board {


  using Platform = daveos::platform::fake::Platform;
  inline constexpr std::size_t kUsbTxCapacity = 4096;


}  // namespace board
