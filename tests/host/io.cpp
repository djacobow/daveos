#include "platform/host/io.hpp"

#include "core/logging/logger.hpp"
#include "core/schedule/application.hpp"
#include "platform/fake/platform.h"

namespace core = tasuki::core;
namespace host = tasuki::platform::host;
using Event = std::variant<std::monostate>;

struct Hello : core::Module<Hello, Event> {
  static constexpr const char* name() { return "hello"; }

  static constexpr auto tasks() {
    return std::array{
        TASUKI_PERIODIC(Hello, Poll, std::chrono::milliseconds{1})};
  }

  void Poll() {
    I_("Hello");
    (void)scheduler().stop();
  }
};

int main(int argc, char**) {
  if (argc > 1) {
    struct Failure {
      core::Status run() { return core::Status::initialization_failed; }
    } failure;

    return host::run(failure);
  }
  tasuki::platform::fake::Platform platform;
  Hello hello;
  auto logger = core::make_logger(
      platform, core::SubscriberList{host::stdout_subscriber()});
  auto app =
      core::make_application<Event>(platform, core::ModuleList{&hello}, logger);
  return host::run(app);
}
