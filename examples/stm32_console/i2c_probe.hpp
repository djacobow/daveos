#pragma once

#include "hal/adapters/i2c_module.hpp"
#include "io.hpp"

namespace app {


  // I2C1 (PB8/PB9) is generated from app.io.yaml as gen::Io::I2c1: an
  // I2cController with the board's traits and the described device table. Its
  // task-time lease excludes scans across a client's transaction sequence.
  using I2cBus = gen::Io::I2c1;
  using I2cProbe = daveos::hal::I2cModule<Event, I2cBus>;


}  // namespace app
