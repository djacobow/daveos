#pragma once

// clang-format off
/* tasuki-io-binding/1
# An SD card (SDHC/SDXC) on an SPI bus, driven by storage::sd::Session. The
# attachment's rate is the startup rate (at most 400 kHz); the session raises
# it to the card's data rate once the card reports it.
compatible: tasuki/sd-spi
description: SD card on SPI (SDHC/SDXC), read and written by sector.
driver:
  type: tasuki::storage::sd::SpiCard<Event, $bus.type, $bus.slot>
  header: storage/sd/card.hpp
  dependency: tasuki-storage
  init: "{$bus.provider}"
consumes:
  bus: {interface: spi, attachment: {mode: {enum: [0]}, rate: {max: 400 kHz}}}
*/
// clang-format on

#include <cstddef>
#include <cstdint>

#include "core/schedule/scheduler.hpp"
#include "hal/status.h"
#include "session.h"

namespace tasuki::storage::sd {


  // A generated IO member owning one SD card's session over a slot of an SPI
  // controller (generated from the description, as stm32::SpiController).
  // The controller provides device<Slot>(controller), set_rate(slot, hz),
  // rate(slot) and reset(callback); the card changes its own device's rate
  // between transactions and resets the bus on request.
  //
  // Execution: the io runtime calls init(scheduler) after the controller and
  //   tick(now) every millisecond; the session's pump yields to the
  //   scheduler, so block reads and writes must come from a task call chain.
  // Lifetime: construction only stores references; the controller outlives
  //   the card.
  template <typename Event, typename Controller, std::size_t Slot>
  class SpiCard {
   public:
    explicit SpiCard(Controller& controller)
        : controller_(controller),
          session_(Controller::template device<Slot>(controller), Speed(),
                   Reset(), Pump()) {}

    SpiCard(const SpiCard&) = delete;
    SpiCard& operator=(const SpiCard&) = delete;

    // Binds the scheduler for transfer timeouts and the pump. The card is
    // not initialized here: request() on the session (or a module's probe)
    // starts that.
    hal::Status init(core::SchedulerInterface<Event>& scheduler) {
      scheduler_ = &scheduler;
      return hal::Status::ok;
    }

    void tick(core::Time) { session_.tick(); }

    Session& session() { return session_; }

    BlockDevice block_device() { return session_.block_device(); }

    // A diagnostics module's hooks; task context, while the session is idle.
    void observe(const Session::Observer& observer) {
      session_.observe(observer);
    }

    std::uint32_t rate() const { return controller_.rate(Slot); }

    // For diagnostics that choose their own rate between transactions.
    hal::Status speed(std::uint32_t hz) {
      return controller_.set_rate(Slot, hz);
    }

    bool faulted() const { return controller_.faulted(); }

    // The SPI controller, for diagnostics (its counters).
    Controller& controller() { return controller_; }

   private:
    Session::Speed Speed() {
      return {this,
              [](void* p, std::uint32_t hz) {
                (void)static_cast<SpiCard*>(p)->speed(hz);
              },
              [](void* p) { return static_cast<SpiCard*>(p)->rate(); }};
    }

    Session::Reset Reset() {
      return {this, [](void* p, hal::Callback<hal::ResetResult> done) {
                return static_cast<SpiCard*>(p)->controller_.reset(done);
              }};
    }

    Transport::Pump Pump() {
      return {this, [](void* context) {
                auto* scheduler = static_cast<SpiCard*>(context)->scheduler_;
                if (!scheduler) {
                  return false;
                }
                const auto status = scheduler->yield();
                return status == core::Status::ok ||
                       status == core::Status::empty ||
                       status == core::Status::depth_limit;
              }};
    }

    Controller& controller_;
    Session session_;
    core::SchedulerInterface<Event>* scheduler_ = nullptr;
  };


}  // namespace tasuki::storage::sd
