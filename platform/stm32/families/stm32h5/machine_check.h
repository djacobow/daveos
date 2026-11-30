#pragma once

#include "machine_check/scan.hpp"

namespace tasuki::platform::stm32h5 {
  struct MachineCheck {
    static std::uintptr_t ram_address(std::size_t offset);
    static std::uintptr_t flash_address(std::size_t offset);
    core::Status registers() const;
    machine_check::Slice ram(std::size_t offset) const;
    machine_check::Slice flash(std::size_t offset) const;
  };
}  // namespace tasuki::platform::stm32h5
