#pragma once

// A recording I2C provider for host tests of generated gen::Io aggregates.

// clang-format off
/* daveos-io-binding/1
compatible: test/fake-i2c
properties:
  instance: {type: instance, required: true}
  rate: {type: frequency, default: 100 kHz}
driver:
  type: testing_io::FakeBus<Event, Platform, $rate, $i2c.count>
  init: "{platform, {{$i2c.table}}}"
provides:
  i2c:
    interface: i2c
    capabilities: {rate: $rate, max_write: 255 bytes, max_read: 255 bytes, probe: true}
*/
// clang-format on

#include <array>
#include <cstdint>
#include <string>
#include <vector>

#include "core/schedule/scheduler.hpp"
#include "hal/i2c/action.hpp"
#include "hal/status.h"
#include "hal/transaction.hpp"

namespace testing_io {

  // Shared across instances so tests can observe init/deinit order.
  inline std::vector<std::string> calls;

  template <typename Event, typename Platform, std::uint32_t RateHz,
            std::size_t N>
  class FakeBus {
   public:
    static constexpr std::uint32_t kRateHz = RateHz;

    FakeBus(Platform& platform,
            std::array<daveos::hal::i2c::Address, N> devices)
        : platform_(platform), devices_(devices) {}

    template <std::size_t Index>
    static daveos::hal::i2c::Device device(FakeBus& owner) {
      static_assert(Index < N);
      return {&owner, Index, &kOperations};
    }

    daveos::hal::Status validate() const {
      calls.push_back("validate");
      return validate_status;
    }

    daveos::hal::Status init(daveos::core::SchedulerInterface<Event>&) {
      calls.push_back("init");
      initialized = init_status == daveos::hal::Status::ok;
      return init_status;
    }

    void deinit() {
      calls.push_back("deinit");
      initialized = false;
    }

    daveos::hal::Statistics statistics() const { return counters; }

    bool faulted() const { return stuck; }

    const std::array<daveos::hal::i2c::Address, N>& devices() const {
      return devices_;
    }

    daveos::hal::Status validate_status = daveos::hal::Status::ok;
    daveos::hal::Status init_status = daveos::hal::Status::ok;
    daveos::hal::Statistics counters{};
    bool initialized = false, stuck = false;

   private:
    using Action = daveos::hal::i2c::Action;
    using Result = daveos::hal::Result<Action>;

    static daveos::hal::Status Start(void*, std::size_t,
                                     std::span<const Action>,
                                     daveos::hal::Callback<Result>,
                                     std::optional<daveos::hal::Duration>) {
      return daveos::hal::Status::busy;
    }

    static daveos::hal::Statistics Statistics(void*, std::size_t) { return {}; }

    static void Clear(void*, std::size_t) {}

    static constexpr daveos::hal::i2c::Device::Operations kOperations{
        Start, Statistics, Clear};

    [[maybe_unused]] Platform& platform_;
    std::array<daveos::hal::i2c::Address, N> devices_;
  };

}  // namespace testing_io
