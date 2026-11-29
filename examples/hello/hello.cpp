#include <cstdio>

#include "core/logging/logger.hpp"
#include "core/schedule/scheduler.hpp"
#include "platform/host/io.hpp"
#ifdef TASUKI_FAKE
#include "platform/fake/platform.h"
using Platform = tasuki::platform::fake::Platform;
#else
#include "platform/host/platform.h"
using Platform = tasuki::platform::host::Platform;
#endif

namespace core = tasuki::core;

namespace app {
  using std::chrono_literals::operator""ms;

  class Hello final : public core::Module<Hello> {
   public:
    static constexpr const char* name() { return "hello"; }

    static constexpr auto tasks() {
      return std::array{TASUKI_TASK(Hello, greet)};
    }

    core::Status init(core::InitStage stage) {
      if (stage == core::InitStage::stage1) {
        return schedule<&Hello::greet>(1ms);
      }
      return core::Status::ok;
    }

    void greet() {
      I_("Hello, Tasuki!");
      scheduler().stop();
    }
  };

  // Passive module construction; scheduler init() binds and initializes them.
  Hello hello;
}  // namespace app

int main() {
  Platform platform;
  auto logger = tasuki::core::make_logger(
      platform, tasuki::core::SubscriberList{
                    tasuki::platform::host::stdout_subscriber()});
  auto scheduler = tasuki::core::make_scheduler(
      platform, tasuki::core::ModuleList{&app::hello}, logger);
  return tasuki::platform::host::run(scheduler);
}
