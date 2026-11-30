#include "machine_check.h"

#include <algorithm>
#include <array>

#include "device.h"
#include "flash_read.h"
#include "machine_check/flash.hpp"
#include "machine_check/ram.hpp"
#include "memory_map.h"
#include "platform/stm32/machine_check/exclude.h"

extern "C" {
extern std::byte _sdata, _sstack, _estack, tasuki_machine_image,
    tasuki_machine_table;
int tasuki_machine_registers();
}

namespace tasuki::platform::stm32h5 {
  namespace {
    constexpr auto ram_capacity = memory::kRamEnd - memory::kRamBase;
    static_assert(TASUKI_MACHINE_RAM_BYTES <= ram_capacity / 2,
                  "March backups exceed chip RAM");
    static_assert(TASUKI_MACHINE_STACK_GUARD_BYTES < ram_capacity,
                  "Stack guard exceeds chip RAM");
    static_assert(TASUKI_MACHINE_FLASH_BYTES <=
                      memory::kFlashEnd - memory::kFlashBase,
                  "CRC block exceeds chip flash");
    constexpr std::size_t ram_bytes = TASUKI_MACHINE_RAM_BYTES;
    // Single cooperative checker. Both phases overwrite their scratch before
    // reading it. The linker excludes this workspace from the RAM sweep.
    std::array<std::uint32_t, 2 * (ram_bytes / sizeof(std::uint32_t))> scratch
        TASUKI_MACHINE_CHECK_EXCLUDE;
  }  // namespace

  std::uintptr_t MachineCheck::ram_address(std::size_t offset) {
    return reinterpret_cast<std::uintptr_t>(&_sdata) + offset;
  }

  std::uintptr_t MachineCheck::flash_address(std::size_t offset) {
    return reinterpret_cast<std::uintptr_t>(&tasuki_machine_image) + offset;
  }

  core::Status MachineCheck::registers() const {
    if (__get_IPSR() ||
        (__get_CONTROL() & (CONTROL_nPRIV_Msk | CONTROL_SPSEL_Msk))) {
      return core::Status::invalid_context;
    }
    const int result = tasuki_machine_registers();
    if (result == 2) {
      return core::Status::busy;
    }
    return result == 0 ? core::Status::ok : core::Status::health_failed;
  }

  machine_check::Slice MachineCheck::ram(std::size_t offset) const {
    const auto base = ram_address(0);
    const auto end = reinterpret_cast<std::uintptr_t>(&_estack);
    const auto mask = __get_PRIMASK();
    __disable_irq();
    // Single stack, privileged thread mode. Leave space below this frame
    // for march(), the hardware exception frame and NMI entry.
    constexpr std::uintptr_t guard = TASUKI_MACHINE_STACK_GUARD_BYTES;
    const std::uintptr_t sp = __get_MSP();
    const auto limit =
        sp > guard ? std::min(end, (sp - guard) & ~std::uintptr_t{3}) : 0;
    if (__get_IPSR() ||
        (__get_CONTROL() & (CONTROL_nPRIV_Msk | CONTROL_SPSEL_Msk)) ||
        sp > end || limit < reinterpret_cast<std::uintptr_t>(&_sstack) ||
        offset % 4) {
      __set_PRIMASK(mask);
      return {core::Status::invalid_context};
    }
    const auto size = limit - base;
    if (offset >= size) {
      __set_PRIMASK(mask);
      return {core::Status::ok, 0, false};
    }
    const auto bytes = std::min<std::size_t>(size - offset, ram_bytes);
    using Word [[gnu::may_alias]] = std::uint32_t;
    const bool good = machine_check::march(
        reinterpret_cast<volatile Word*>(base + offset), bytes / sizeof(Word),
        [] { __DSB(); }, scratch);
    __DSB();
    __set_PRIMASK(mask);
    return {good ? core::Status::ok : core::Status::health_failed,
            offset + bytes == size ? 0 : offset + bytes};
  }

  machine_check::Slice MachineCheck::flash(std::size_t offset) const {
    const auto base = flash_address(0);
    const auto table = reinterpret_cast<std::uintptr_t>(&tasuki_machine_table);
    const bool slot_b = TASUKI_MACHINE_TABLES == 2 &&
                        base >= memory::kFlashBase + memory::kBankSize;
    return machine_check::check_flash<TASUKI_MACHINE_FLASH_BYTES>(
        base, table, offset, detail::read_flash,
        std::as_writable_bytes(std::span(scratch)), slot_b);
  }
}  // namespace tasuki::platform::stm32h5
