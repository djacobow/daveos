#pragma once

#include "drivers/adapters/ssd1306.hpp"
#include "io.hpp"

namespace app {


  // The H755's SSD1306 driven from the H563 over the remote bus (feature
  // remote-bus): the same module as the H755's local `display`, on the
  // generated remote provider instead of I2C1.
  using RemoteDisplay = tasuki::drivers::Ssd1306Module<gen::Io::H755, Event>;


}  // namespace app
