// Storage: the UART console and the SD card on SPI1 (both from generated IO:
// app.io.yaml), board commands, a module probing the card (card.hpp) and
// storage::Module's FAT commands. SD payloads use interrupts, not DMA, so one
// SPI1 handler, routed to the generated controller, serves both boards.
#include "appmain.h"

#include "card.hpp"
#include "core/foundation/startup.hpp"
#include "core/logging/logger.hpp"
#include "core/schedule/application.hpp"
#include "io.hpp"
#include "platform/stm32/boards/board.hpp"
#include "platform/stm32/console/console.hpp"
#include "storage/module.hpp"

namespace app {
  namespace stm32 = tasuki::platform::stm32;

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
  Card card{io.sd0};
  tasuki::storage::Module<Event> filesystem{io.sd0.block_device()};
  auto modules = console.modules(io.runtime, board_commands, card, filesystem);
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

extern "C" void SPI1_IRQHandler() { app::io.spi1.interrupt(); }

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
