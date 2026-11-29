#pragma once
// The chip's flash and main RAM, from its description (targets/chips/), which
// the build defines as TASUKI_FLASH_* and TASUKI_RAM_* for STM32 builds. Host
// tests of this family's code get the STM32H563ZI's map.
#include <cstdint>

#if !defined(TASUKI_FLASH_BASE)
#if defined(__arm__)
#error "TASUKI_FLASH_BASE is not defined: build through Tasuki's meson.build"
#endif
#define TASUKI_FLASH_BASE 0x08000000u
#define TASUKI_FLASH_SIZE 0x200000u
#define TASUKI_FLASH_BANK_SIZE 0x100000u
#define TASUKI_FLASH_SECTOR_SIZE 0x2000u
#define TASUKI_RAM_BASE 0x20000000u
#define TASUKI_RAM_END 0x200a0000u
#endif

namespace tasuki::platform::stm32h5::memory {
  inline constexpr std::uint32_t kFlashBase = TASUKI_FLASH_BASE;
  inline constexpr std::uint32_t kFlashEnd =
      TASUKI_FLASH_BASE + TASUKI_FLASH_SIZE;
  inline constexpr std::uint32_t kBankSize = TASUKI_FLASH_BANK_SIZE;
  inline constexpr std::uint32_t kSectorSize = TASUKI_FLASH_SECTOR_SIZE;
  inline constexpr std::uint32_t kRamBase = TASUKI_RAM_BASE;
  inline constexpr std::uint32_t kRamEnd = TASUKI_RAM_END;
}  // namespace tasuki::platform::stm32h5::memory
