#pragma once

#include <cstdint>
#include <optional>
#include <vector>

#include "catch_amalgamated.hpp"
#include "hal/i2c/action.hpp"
#include "hal/transaction.hpp"
#include "support.hpp"

namespace testing {

  namespace hal = tasuki::hal;
  namespace i2c = tasuki::hal::i2c;

  // An I2C provider fake for bus-tool tests: one responding address,
  // optional failure at an address, a stuck flag for startup recovery.
  struct NamedBus {
    const char* label;
    bool leased = false, stuck = false;
    std::size_t resets = 0;
    hal::Statistics counters{};
    std::size_t probes = 0, snapshots = 0, releases = 0;
    std::uint8_t responding = 0x68;
    std::optional<std::uint8_t> fail_at{};
    std::size_t busy = 0;  // reject this many probes/resets as busy
    std::vector<std::uint8_t> addresses{};

    const char* name() const { return label; }

    hal::Status init(testing::core::SchedulerInterface<testing::Event>&) {
      return hal::Status::ok;
    }

    void deinit() {}

    bool acquire() {
      if (leased) {
        return false;
      }
      leased = true;
      return true;
    }

    void release() {
      leased = false;
      ++releases;
    }

    hal::Statistics statistics() {
      ++snapshots;
      return counters;
    }

    bool needs_reset() const { return stuck; }

    bool faulted() const { return stuck; }

    std::size_t failing_resets = 0;  // resets that leave the bus stuck

    hal::Status reset(hal::Callback<hal::ResetResult> callback,
                      std::optional<hal::Duration>) {
      REQUIRE(leased);
      ++resets;
      if (failing_resets) {
        --failing_resets;
        callback({hal::Status::faulted});
        return hal::Status::ok;
      }
      stuck = false;
      callback({hal::Status::ok});
      return hal::Status::ok;
    }

    hal::Status probe(i2c::Address address, i2c::Callback callback,
                      std::optional<hal::Duration>) {
      REQUIRE(leased);
      if (busy) {
        --busy;
        return hal::Status::busy;
      }
      ++probes;
      addresses.push_back(address.value);
      const auto status = fail_at == address.value      ? hal::Status::timeout
                          : address.value == responding ? hal::Status::ok
                                                        : hal::Status::nack;
      callback({status, status == hal::Status::ok ? 1u : 0u, {}});
      return hal::Status::ok;
    }
  };
}  // namespace testing
