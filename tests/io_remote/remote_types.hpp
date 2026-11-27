#pragma once

// Application types the two generated test headers expect.
#include "fake_io.hpp"
#include "loopback.hpp"
#include "sim_i2c.hpp"
#include "support.hpp"

namespace server_side {
  using Event = testing::Event;
  using Platform = testing::Fake;
}  // namespace server_side

namespace client_side {
  using Event = testing::Event;
  using Platform = testing::Fake;
}  // namespace client_side
