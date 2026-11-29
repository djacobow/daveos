#pragma once

#include "application.h"
#include "drivers/adapters/line_loopback.hpp"
#include "io.hpp"

namespace app {


  // `wire` commands over the generated loopback (wire0: PA8 <-> PE11).
  using Wire = tasuki::drivers::WireModule<Event>;


}  // namespace app
