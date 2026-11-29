// Storage: the UART console and the SD card on SPI1 (both from generated IO:
// app.io.yaml), board commands, a module probing the card (card.hpp) and
// storage::Module's FAT commands. SD payloads use interrupts, not DMA, so one
// SPI1 handler, routed to the generated controller, serves both boards.
#include "appmain.h"

#include "board_console.hpp"
#include "card.hpp"
#include "io.hpp"
#include "storage/module.hpp"

namespace app {

  Card card{board::console::io.sd0};
  tasuki::storage::Module<Event> filesystem{
      board::console::io.sd0.block_device()};
  auto application = board::console::MakeApplication(card, filesystem);
}  // namespace app

extern "C" void TIM2_IRQHandler() { board::console::TimerInterrupt(); }

extern "C" void SPI1_IRQHandler() { board::console::io.spi1.interrupt(); }

extern "C" void appmain() { board::console::Run(app::application); }
