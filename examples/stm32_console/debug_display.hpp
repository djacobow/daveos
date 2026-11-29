#pragma once

#include "display.hpp"
#include "util/version_stamp.h"

namespace app {


  // Example content is independent of optional network/OTP modules. Five
  // middle rows are available; H755 has no provisioned serial-number service.
  inline void DebugDisplayLine(void*, std::size_t row, std::span<char> output) {
    const auto& version = tasuki::build::kApplicationVersion;
    switch (row) {
      case 0:
        ::tasuki::core::format_to(output, "Tasuki {}", board::kName);
        break;
      case 1:
        ::tasuki::core::format_to(output, "Git {.8}{}", version.commit,
                                  version.dirty ? " dirty" : "");
        break;
      default:
        break;
    }
  }

  using DebugDisplay = tasuki::drivers::DebugDisplay<Platform, Display, Event>;


}  // namespace app
