#pragma once

// Application types the generated test header (gen::Io) expects.
#include "fake_bus.hpp"
#include "fake_io.hpp"
#include "support.hpp"

namespace testing_io {
  using Event = testing::Event;
  using Platform = testing::Fake;
}  // namespace testing_io
