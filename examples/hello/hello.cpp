#include <cstdio>

#include "core/schedule/application.hpp"
#include "platform/host/io.hpp"
#include "platform/host/platform.h"

namespace core = tasuki::core;
namespace host = tasuki::platform::host;

struct Hello : core::Module<Hello> {
  static constexpr const char* name() { return "hello"; }

  static constexpr auto tasks() {
    return std::array{
        TASUKI_PERIODIC(Hello, Poll, std::chrono::milliseconds{1})};
  }

  void Poll() {
    std::puts("Hello, Tasuki!");
    (void)scheduler().stop();
  }
};

int main() {
  host::Platform platform;
  Hello hello;
  auto app = core::make_application(platform, core::ModuleList{&hello});
  return host::run(app);
}
