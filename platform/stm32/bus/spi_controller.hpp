#pragma once

#include <array>
#include <cstdint>
#include <optional>

#include "core/schedule/scheduler.hpp"
#include "hal/adapters/tasuki.hpp"
#include "hal/controller.hpp"
#include "hal/spi/action.hpp"
#include "platform/stm32/gpio.hpp"

namespace tasuki::platform::stm32 {


  // One STM32 SPI peripheral as a Tasuki IO provider, the SPI counterpart of
  // I2cController. Board-owned Hardware traits supply what the description
  // does not own: Backend/Critical/Dma types, kName, kIrq, kKernelHz, the
  // peripheral, the DMA staging buffers, and Prepare()/Reset() (clocks and
  // the SCK/MISO/MOSI pin mux). Each attached device has its own chip select,
  // a GPIO this controller sets up as a deasserted push-pull output, and its
  // own mode and maximum rate. `dma` selects the traits' DMA engine for large
  // actions (staging copies; callers' buffers are never DMA targets).
  //
  // Admission/ownership/execution/deadline/failure: as hal::Controller.
  // Rate: set_rate() changes one device's rate between transactions (an SD
  // card starts at 400 kHz or less, then runs at its data rate).
  // Lifetime: construction is passive; init(scheduler) runs in task context
  // before any transfer; quiesce interrupts before destruction.
  template <typename Event, typename Platform, typename Hardware, std::size_t N>
  class SpiController {
    using Status = hal::Status;
    using Scheduler = core::SchedulerInterface<Event>;
    using Clock = hal::TasukiClock<Scheduler, Platform>;
    using Backend = typename Hardware::Backend;
    using Critical = typename Hardware::Critical;
    using Dma = typename Hardware::Dma;
    using Bus = hal::Controller<Backend, Clock, Critical, N>;

   public:
    using Config = typename Backend::Config;
    using Counters = typename Backend::Counters;
    static constexpr std::size_t kDevices = N;

    SpiController(Platform& platform, bool dma,
                  const std::array<Config, N>& devices)
        : clock_(platform),
          dma_engine_(Hardware::DmaBuffers()),
          backend_(Hardware::Peripheral(), Hardware::kIrq, Hardware::kKernelHz,
                   {this, Prepare, Reset, nullptr},
                   dma ? dma_engine_.operations() : detail::SpiDma{}),
          bus_(backend_, clock_, critical_, devices) {}

    SpiController(const SpiController&) = delete;
    SpiController& operator=(const SpiController&) = delete;

    static constexpr const char* name() { return Hardware::kName; }

    // Wiring takes addresses only; no construction-order dependency.
    template <std::size_t Index>
    static hal::spi::Device device(SpiController& owner) {
      return Bus::template bind<Index>(owner.bus_);
    }

    Status validate() const { return bus_.validate(); }

    Status init(Scheduler& scheduler) {
      clock_.bind(scheduler);
      return bus_.init();
    }

    void deinit() { bus_.deinit(); }

    // The peripheral's (and, with DMA, its channels') interrupt.
    void interrupt() {
      ++interrupts_;
      bus_.interrupt();
    }

    // Interrupts routed here since startup (for diagnostics).
    std::uint32_t interrupts() const { return interrupts_; }

    hal::Statistics statistics() { return bus_.statistics(); }

    // Backend counters (polls, DMA chunks and bytes), read with interrupts
    // masked so the fields agree.
    Counters counters() {
      critical_.enter();
      const auto counters = backend_.counters();
      critical_.leave();
      return counters;
    }

    Status reset(hal::Callback<hal::ResetResult> callback,
                 std::optional<hal::Duration> timeout = std::nullopt) {
      return bus_.reset(callback, timeout);
    }

    bool faulted() const { return bus_.faulted(); }

    bool needs_reset() const { return bus_.faulted(); }

    // Task context, between this controller's transactions.
    Status set_rate(std::size_t device, std::uint32_t maximum_hz) {
      auto config = bus_.configuration(device);
      config.maximum_hz = maximum_hz;
      return bus_.reconfigure(device, config);
    }

    std::uint32_t rate(std::size_t device) const { return bus_.rate(device); }

   private:
    static Status Prepare(void* self) {
      const auto status = Hardware::Prepare();
      if (status != Status::ok) {
        return status;
      }
      // Chip selects: deasserted before the pins are driven.
      auto& owner = *static_cast<SpiController*>(self);
      for (std::size_t i = 0; i < N; ++i) {
        const auto& cs = owner.bus_.configuration(i).cs;
        ConfigureOutput(cs.port, cs.mask, !cs.active_high);
      }
      return Status::ok;
    }

    static void Reset(void*) { Hardware::Reset(); }

    Clock clock_;
    Critical critical_;
    Dma dma_engine_;
    Backend backend_;
    Bus bus_;
    std::uint32_t interrupts_ = 0;
  };


}  // namespace tasuki::platform::stm32
