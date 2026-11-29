#pragma once

#include "application.h"
#include "drivers/adapters/nca9555.hpp"
#include "io.hpp"

namespace app {


  // `exp` commands over the generated NCA9555 (gen::Io::Exp0 on I2C4); the io
  // runtime initializes I2C4 and ticks the expander.
  using Expander =
      tasuki::drivers::ExpanderModule<Event, Platform, gen::Io::Exp0>;


}  // namespace app
