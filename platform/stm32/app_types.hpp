#pragma once

// The types generated IO code (io.hpp) names, for an application without
// events of its own: list this file under `headers:` in app.io.yaml. An app
// with application events supplies its own header defining app::Event.
#include "board_config.h"
#include "core/schedule/module.hpp"

namespace app {
  namespace core = daveos::core;
  using Platform = board::Platform;
  using Event = daveos::core::NoEvent;
}  // namespace app
