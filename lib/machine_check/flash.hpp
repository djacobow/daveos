#pragma once

#include <algorithm>
#include <array>
#include <span>

#include "scan.hpp"
#include "util/crc32.h"
#include "util/wire.h"

namespace tasuki::machine_check {
  // Contiguous image followed by one little-endian CRC per block. Use the
  // platform reader for both reads so busy, ECC and access rules apply equally.
  template <std::size_t Block, typename Read>
  Slice check_flash(std::uintptr_t base, std::uintptr_t table,
                    std::size_t offset, Read read, std::span<std::byte> scratch,
                    unsigned slot = 0) {
    static_assert(Block > 0);
    if (table <= base || offset >= table - base || offset % Block ||
        scratch.empty()) {
      return {core::Status::invalid_argument};
    }
    const auto length = table - base;
    const auto bytes = std::min<std::size_t>(length - offset, Block);
    std::uint32_t crc = 0;
    for (std::size_t done = 0; done < bytes;) {
      const auto part = scratch.first(std::min(scratch.size(), bytes - done));
      const auto status = read(base + offset + done, part);
      if (status != core::Status::ok) {
        return {status};
      }
      crc = util::crc32::update(crc, part);
      done += part.size();
    }
    std::array<std::byte, 4> expected;
    const auto blocks = (length - 1) / Block + 1;
    const auto index = slot * blocks + offset / Block;
    const auto status = read(table + index * expected.size(), expected);
    if (status != core::Status::ok) {
      return {status};
    }
    if (crc != util::wire::read32(expected, 0)) {
      return {core::Status::checksum_error};
    }
    return {core::Status::ok, offset + bytes == length ? 0 : offset + bytes};
  }

  template <std::size_t Block, typename Read>
  Slice check_flash(std::uintptr_t base, std::uintptr_t table,
                    std::size_t offset, Read read, unsigned slot = 0) {
    std::array<std::byte, Block> scratch;
    return check_flash<Block>(base, table, offset, read, scratch, slot);
  }
}  // namespace tasuki::machine_check
