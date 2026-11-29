#pragma once

#include "core/foundation/types.hpp"

namespace tasuki::watchdog {


  // Borrowed hardware driver, independent of scheduler/module templates.
  struct Driver {
    void* context = nullptr;
    core::Status (*start)(void*, core::Time) = nullptr;
    core::Status (*feed)(void*) = nullptr;
  };


}  // namespace tasuki::watchdog
