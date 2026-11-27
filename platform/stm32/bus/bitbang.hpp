#pragma once

// clang-format off
/* daveos-io-binding/1
# Software I2C on two MCU pins: hal::i2c::BitBang under the same
# hal::Controller as the hardware I2C, so consumers, `io scan/reset` and
# recovery behave the same; only the speed differs.
compatible: daveos/i2c-bitbang
description: I2C controller in software on two open-drain MCU pins, paced by DaveOS timers.
driver:
  type: daveos::platform::stm32::BitBangI2c<Event, Platform, board::I2cCritical, daveos::platform::stm32::OpenDrainPin<'$scl.port', $scl.index>, daveos::platform::stm32::OpenDrainPin<'$sda.port', $sda.index>, $rate, $i2c.count>
  init: '{platform, {{$i2c.table}}, "$name"}'
properties:
  scl: {type: pin, required: true}
  sda: {type: pin, required: true}
  # One timer step per half bit: 20 kHz is 25 us steps.
  rate: {type: frequency, default: 20 kHz, max: 40 kHz}
  name: {type: string, default: bitbang, description: Bus name shown by the io and i2c commands.}
provides:
  i2c:
    interface: i2c
    capabilities:
      rate: $rate
      max_write: 65535 bytes
      max_read: 65535 bytes
      repeated_start: full
      probe: true
      completion: interrupt     # DaveOS timer callbacks
*/
// clang-format on

#include <array>
#include <cstdint>
#include <optional>

#include "core/schedule/scheduler.hpp"
#include "hal/adapters/daveos.hpp"
#include "hal/controller.hpp"
#include "hal/i2c/bitbang.hpp"
#include "platform/stm32/gpio.hpp"

namespace daveos::platform::stm32 {


  // The same surface as I2cController (device<Index>, lease, probe, reset,
  // statistics), so generated code and command modules can use either.
  // Timer budget: three DaveOS timers (controller deadline and pause, and
  // the bit step). Lifetime and contexts as I2cController.
  template <typename Event, typename Platform, typename Critical, typename Scl,
            typename Sda, std::uint32_t RateHz, std::size_t N>
  class BitBangI2c {
    using Status = hal::Status;
    using Scheduler = core::SchedulerInterface<Event>;
    using Clock = hal::DaveOsClock<Scheduler, Platform>;
    using Lines = OpenDrainLines<Scl, Sda>;
    using Backend = hal::i2c::BitBang<Lines, Clock>;
    using Bus = hal::Controller<Backend, Clock, Critical, N>;
    static_assert(RateHz > 0 && RateHz <= Backend::kMaxRateHz);

   public:
    static constexpr std::uint32_t kRateHz = RateHz;
    static constexpr std::size_t kDevices = N;

    BitBangI2c(Platform& platform, std::array<hal::i2c::Address, N> devices,
               const char* name)
        : name_(name),
          clock_(platform),
          backend_(lines_, clock_, RateHz),
          bus_(backend_, clock_, critical_, Configs(devices)) {
      backend_.wake(core::TimerCallback::bind<&BitBangI2c::interrupt>(*this));
    }

    BitBangI2c(const BitBangI2c&) = delete;
    BitBangI2c& operator=(const BitBangI2c&) = delete;

    const char* name() const { return name_; }

    template <std::size_t Index>
    static hal::i2c::Device device(BitBangI2c& owner) {
      return Bus::template bind<Index>(owner.bus_);
    }

    bool acquire() {
      if (leased_) {
        return false;
      }
      leased_ = true;
      return true;
    }

    void release() { leased_ = false; }

    Status validate() const { return bus_.validate(); }

    Status init(Scheduler& scheduler) {
      clock_.bind(scheduler);
      return bus_.init();
    }

    void deinit() { bus_.deinit(); }

    // Timer step entry; also safe to call from a stray bus IRQ route.
    void interrupt() { bus_.interrupt(); }

    hal::Statistics statistics() { return bus_.statistics(); }

    Status probe(hal::i2c::Address address, hal::i2c::Callback callback,
                 std::optional<hal::Duration> timeout) {
      return bus_.probe(address, callback, timeout);
    }

    Status transfer(hal::i2c::Address address,
                    std::span<const hal::i2c::Action> actions,
                    hal::i2c::Callback callback,
                    std::optional<hal::Duration> timeout) {
      return bus_.transfer(address, actions, callback, timeout);
    }

    Status reset(hal::Callback<hal::ResetResult> callback,
                 std::optional<hal::Duration> timeout) {
      return bus_.reset(callback, timeout);
    }

    bool needs_reset() const { return bus_.faulted(); }

    bool faulted() const { return bus_.faulted(); }

   private:
    static std::array<typename Backend::Config, N> Configs(
        const std::array<hal::i2c::Address, N>& devices) {
      std::array<typename Backend::Config, N> configs{};
      for (std::size_t i = 0; i < N; ++i) {
        configs[i] = {devices[i]};
      }
      return configs;
    }

    const char* name_;
    Clock clock_;
    Lines lines_;
    Backend backend_;
    Critical critical_;
    Bus bus_;
    bool leased_ = false;
  };


}  // namespace daveos::platform::stm32
