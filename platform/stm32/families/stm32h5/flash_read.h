#pragma once

#include <span>

#include "core/foundation/types.hpp"
#include "otp_ecc.h"

namespace tasuki::platform::stm32h5::detail {


  // Internal single-core interrupt bridge. Accesses are synchronous and are
  // not permitted from other callbacks/interrupt handlers during a read.
  struct Halfword {
    std::uint16_t value;
    Cell state;
  };

  bool flash_busy();
  core::Status read_flash(std::uint32_t address, std::span<std::byte> bytes);
  Halfword read_otp(std::uint32_t address);


}  // namespace tasuki::platform::stm32h5::detail
