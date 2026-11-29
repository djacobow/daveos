#pragma once

#include <array>
#include <cstdint>

#include "board_config.h"
#include "platform/stm32/boards/spi1.hpp"
#include "platform/stm32/bus/spi_controller.hpp"
#include "storage/sd/session.h"

namespace daveos::platform::stm32 {


  // Nucleo SD fixture: an SD card on SPI1 (board::io::SPI1Traits) with GPIO
  // chip select PD14 and optional DMA payloads, driving a storage::sd::Session.
  // Not a module: the owning module calls init() in stage1, tick() from a
  // task, and routes SPI1 (and DMA, if enabled) interrupts to interrupt().
  // Construction is passive. The session's pump yields to the scheduler, so
  // block reads/writes must come from a task call chain.
  template <typename Event>
  class SdCard {
    using Session = storage::sd::Session;
    using Controller =
        SpiController<Event, board::Platform, board::io::SPI1Traits, 1>;

   public:
    struct Counters {
      std::uint32_t interrupts = 0, polls = 0, dma_chunks = 0, dma_bytes = 0;
    };

    SdCard(board::Platform& platform, bool dma,
           const Session::Observer& observer = {})
        : controller_(
              platform, dma,
              // Starts at the SD startup rate; the session raises it.
              {{{{GPIOD, GPIO_PIN_14, false}, Session::kStartupHz, 0, false}}}),
          session_(Controller::template device<0>(controller_), SpeedHooks(),
                   ResetHooks(), PumpHook(), observer) {}

    SdCard(const SdCard&) = delete;
    SdCard& operator=(const SdCard&) = delete;

    // Stage1: bind the scheduler (timeouts and the pump) and set up SPI1.
    hal::Status init(core::SchedulerInterface<Event>& scheduler) {
      scheduler_ = &scheduler;
      return controller_.init(scheduler);
    }

    void interrupt() {
      ++interrupts_;
      controller_.interrupt();
    }

    void tick() { session_.tick(); }

    Session& session() { return session_; }

    storage::BlockDevice block_device() { return session_.block_device(); }

    Counters counters() {
      const auto spi = controller_.counters();
      return {interrupts_, spi.polls, spi.dma_chunks, spi.dma_bytes};
    }

    bool faulted() const { return controller_.faulted(); }

    std::uint32_t rate() { return controller_.rate(0); }

    // For diagnostics that choose their own rate between transactions.
    void speed(std::uint32_t hz) { (void)controller_.set_rate(0, hz); }

   private:
    Session::Speed SpeedHooks() {
      return {
          this,
          [](void* p, std::uint32_t hz) {
            (void)static_cast<SdCard*>(p)->controller_.set_rate(0, hz);
          },
          [](void* p) { return static_cast<SdCard*>(p)->controller_.rate(0); }};
    }

    Session::Reset ResetHooks() {
      return {this, [](void* p, hal::Callback<hal::ResetResult> done) {
                return static_cast<SdCard*>(p)->controller_.reset(done);
              }};
    }

    storage::sd::Transport::Pump PumpHook() {
      return {this, [](void* context) {
                auto* scheduler = static_cast<SdCard*>(context)->scheduler_;
                if (!scheduler) {
                  return false;
                }
                const auto status = scheduler->yield();
                return status == core::Status::ok ||
                       status == core::Status::empty ||
                       status == core::Status::depth_limit;
              }};
    }

    std::uint32_t interrupts_ = 0;
    Controller controller_;
    Session session_;
    core::SchedulerInterface<Event>* scheduler_ = nullptr;
  };


}  // namespace daveos::platform::stm32
