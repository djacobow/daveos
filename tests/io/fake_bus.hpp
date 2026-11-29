#pragma once

// A recording I2C provider for host tests of generated gen::Io aggregates.

// clang-format off
/* tasuki-io-binding/1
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
            std::array<tasuki::hal::i2c::Address, N> devices)
        : platform_(platform), devices_(devices) {}

    template <std::size_t Index>
    static tasuki::hal::i2c::Device device(FakeBus& owner) {
      static_assert(Index < N);
      return {&owner, Index, &kOperations};
    }

    tasuki::hal::Status validate() const {
      calls.push_back("validate");
      return validate_status;
    }

    tasuki::hal::Status init(tasuki::core::SchedulerInterface<Event>&) {
      calls.push_back("init");
      initialized = init_status == tasuki::hal::Status::ok;
      return init_status;
    }

    void deinit() {
      calls.push_back("deinit");
      initialized = false;
    }

    tasuki::hal::Statistics statistics() const { return counters; }

    bool faulted() const { return stuck; }

    const std::array<tasuki::hal::i2c::Address, N>& devices() const {
      return devices_;
    }

    tasuki::hal::Status validate_status = tasuki::hal::Status::ok;
    tasuki::hal::Status init_status = tasuki::hal::Status::ok;
    tasuki::hal::Statistics counters{};
    bool initialized = false, stuck = false;

   private:
    using Action = tasuki::hal::i2c::Action;
    using Result = tasuki::hal::Result<Action>;

    static tasuki::hal::Status Start(void*, std::size_t,
                                     std::span<const Action>,
                                     tasuki::hal::Callback<Result>,
                                     std::optional<tasuki::hal::Duration>) {
      return tasuki::hal::Status::busy;
    }

    static tasuki::hal::Statistics Statistics(void*, std::size_t) { return {}; }

    static void Clear(void*, std::size_t) {}

    static constexpr tasuki::hal::i2c::Device::Operations kOperations{
        Start, Statistics, Clear};

    [[maybe_unused]] Platform& platform_;
    std::array<tasuki::hal::i2c::Address, N> devices_;
  };

}  // namespace testing_io
