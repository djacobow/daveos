#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <span>

namespace tasuki::machine_check {
  inline constexpr std::size_t kRamWords = 16;

  // Caller owns the range and supplies disjoint scratch for two copies.
  // Volatile accesses force each bus transaction. The cell type can also model
  // a failing memory device in host tests.
  template <typename Word, typename Barrier>
  bool march(Word* words, std::size_t count, Barrier barrier,
             std::span<std::uint32_t> scratch) {
    if (!count || count > scratch.size() / 2) {
      return false;
    }
    volatile std::uint32_t* backup = scratch.data();
    volatile std::uint32_t* inverse = backup + count;
    for (std::size_t i = 0; i < count; ++i) {
      backup[i] = words[i];
      inverse[i] = ~static_cast<std::uint32_t>(words[i]);
    }
    for (std::size_t i = 0; i < count; ++i) {
      if (backup[i] != ~inverse[i]) {
        return false;
      }
    }

    constexpr auto ones = UINT32_MAX;
    for (std::size_t i = 0; i < count; ++i) {
      words[i] = 0;
    }
    barrier();
    bool good = true;
    // March C-: up (r0,w1), up (r1,w0), down (r0,w1), down (r1,w0).
    for (unsigned pass = 0; pass < 4; ++pass) {
      const std::uint32_t expected = (pass & 1) ? ones : 0;
      for (std::size_t j = 0; j < count; ++j) {
        const auto i = pass < 2 ? j : count - 1 - j;
        good &= words[i] == expected;
        words[i] = ~expected;
      }
      barrier();
    }
    for (std::size_t i = 0; i < count; ++i) {
      good &= words[i] == 0;
    }
    for (std::size_t i = 0; i < count; ++i) {
      words[i] = backup[i];
    }
    barrier();
    for (std::size_t i = 0; i < count; ++i) {
      good &= words[i] == backup[i];
      good &= backup[i] == ~inverse[i];
    }
    return good;
  }

  template <typename Word, typename Barrier>
  bool march(Word* words, std::size_t count, Barrier barrier) {
    std::array<std::uint32_t, kRamWords * 2> scratch;
    return march(words, count, barrier, scratch);
  }
}  // namespace tasuki::machine_check
