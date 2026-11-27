#pragma once

#include <array>
#include <cstdint>
#include <optional>

#include "core/schedule/scheduler.hpp"
#include "hal/adapters/daveos.hpp"
#include "hal/controller.hpp"
#include "hal/i2c/action.hpp"

namespace daveos::platform::stm32 {


  // One STM32 I2C peripheral as a DaveOS IO provider (binding st/stm32-i2c in
  // driver.h). Board-owned Hardware traits supply what the description does
  // not own (decision D1): Backend/Critical/RecoveryPins types, kName, the
  // peripheral and IRQs, the board-validated TIMINGR and its effective rate,
  // and Prepare/Reset/Idle/MakeRecoveryPins(). RateHz is the description's
  // rate; it must equal the board's, so the two cannot drift.
  //
  // Admission/ownership/execution/deadline/failure: as hal::Controller.
  // Lease: a task-time acquire()/release() excludes other clients (scans,
  // resets) across a client's sequence of transactions.
  // Lifetime: construction is passive; init(scheduler) runs in task context
  // before any transfer; quiesce interrupts before destruction.
  template <typename Event, typename Platform, typename Hardware,
            std::uint32_t RateHz, std::size_t N>
  class I2cController {
    static_assert(RateHz == Hardware::kRateHz,
                  "IO description rate differs from the board's I2C timing");
    using Status = hal::Status;
    using Scheduler = core::SchedulerInterface<Event>;
    using Clock = hal::DaveOsClock<Scheduler, Platform>;
    using Backend = typename Hardware::Backend;
    using Critical = typename Hardware::Critical;
    using Bus = hal::Controller<Backend, Clock, Critical, N>;

   public:
    static constexpr std::size_t kDevices = N;
    static constexpr std::uint32_t kRateHz = RateHz;

    I2cController(Platform& platform, std::array<hal::i2c::Address, N> devices)
        : clock_(platform),
          backend_(Hardware::Peripheral(), Hardware::kEventIrq,
                   Hardware::kErrorIrq, Hardware::kTiming, Hardware::kRateHz,
                   {nullptr, Prepare, Reset, Idle},
                   recovery_pins_.operations()),
          bus_(backend_, clock_, critical_, Configs(devices)) {}

    I2cController(const I2cController&) = delete;
    I2cController& operator=(const I2cController&) = delete;

    static constexpr const char* name() { return Hardware::kName; }

    // Wiring takes addresses only; no construction-order dependency.
    template <std::size_t Index>
    static hal::i2c::Device device(I2cController& owner) {
      return Bus::template bind<Index>(owner.bus_);
    }

    // Task context only; see the class comment.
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

    static Status Prepare(void*) { return Hardware::Prepare(); }

    static void Reset(void*) { Hardware::Reset(); }

    static bool Idle(void*) { return Hardware::Idle(); }

    Clock clock_;
    typename Hardware::RecoveryPins recovery_pins_{
        Hardware::MakeRecoveryPins()};
    Backend backend_;
    Critical critical_;
    Bus bus_;
    bool leased_ = false;
  };


}  // namespace daveos::platform::stm32
