#pragma once

#include "io.hpp"

namespace app {


  // I2C1 (PB8/PB9, or its bit-banged replacement) is generated from the IO
  // description as gen::Io::I2c1. Its task-time lease excludes `io scan` and
  // `io reset` across a client's transaction sequence.
  using I2cBus = gen::Io::I2c1;


}  // namespace app
