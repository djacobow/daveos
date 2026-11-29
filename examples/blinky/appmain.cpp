// Blinky: a UART console with the board commands, and the board's first LED
// (its `led1` signal) toggled every 500 ms. io.hpp is generated from
// app.io.yaml and the board's description.
#include "appmain.h"

#include "core/foundation/startup.hpp"
#include "core/logging/logger.hpp"
#include "core/schedule/application.hpp"
#include "io.hpp"
#include "platform/stm32/boards/board.hpp"
#include "platform/stm32/console/console.hpp"

namespace app {
  namespace stm32 = tasuki::platform::stm32;
  using std::chrono_literals::operator""ms;

  class Blink final : public core::Module<Blink, Event> {
   public:
    explicit Blink(gen::Io& io) : io_(io) {}

    static constexpr const char* name() { return "blink"; }

    static constexpr auto tasks() {
      return std::array{TASUKI_PERIODIC(Blink, Toggle, 500ms)};
    }

   private:
    void Toggle() {
      on_ = !on_;
      (void)io_.signals.write(gen::signals::led1, on_);
    }

    gen::Io& io_;
    bool on_ = false;
  };

  // File-scope objects: constructors only store references; initialization
  // happens in application.run().
  Platform platform;
  // Built at startup, not stored as a mostly-zero image (core::Static).
  core::Static<gen::Io> io{platform};
  tasuki::console::Console<Event, Platform,
                           std::tuple_size_v<decltype(gen::Io::console_ports)>>
      terminal{platform, io.console_ports};
  stm32::Console console{terminal};

  void LogStatistics(core::SchedulerInterface<Event>& scheduler) {
    console.log_statistics(scheduler);
  }

  stm32::Board<Event> board_commands{platform, LogStatistics};
  Blink blink{io};
  auto modules = console.modules(io.runtime, board_commands, blink);
  auto logger = core::make_logger(platform, console.subscribers());
  auto application = core::make_application<Event>(platform, modules, logger,
                                                   console.sources());
  Platform* active_platform = nullptr;
}  // namespace app

extern "C" void TIM2_IRQHandler() {
  if (app::active_platform) {
    app::active_platform->interrupt();
  }
}

// The board's generated main() calls this after clocks and peripherals are set
// up. Returning from run() means initialization failed: stop and halt.
extern "C" void appmain() {
  if (app::platform.init(board::TimerClock()) != app::core::Status::ok) {
    Error_Handler();
  }
  app::active_platform = &app::platform;
  (void)app::application.run();
  app::console.stop();
  app::platform.quiesce();
  app::active_platform = nullptr;
  Error_Handler();
}
