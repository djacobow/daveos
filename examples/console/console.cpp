#include "console/console.hpp"

#include "core/logging/logger.hpp"
#include "core/schedule/application.hpp"
#include "platform/host/io.hpp"
#include "platform/host/platform.h"
#include "platform/host/stdio_stream.hpp"

namespace core = daveos::core;

namespace app {

  using Event = daveos::core::NoEvent;
  using Platform = daveos::platform::host::Platform;

  // The application's commands. Input and log output belong to the shared
  // console (`terminal` below), the same one a board runs over its UART, USB
  // and TCP ports; here its one port is stdin/stdout.
  class Console : public core::Module<Console, Event> {
   public:
    static constexpr const char* name() { return "console"; }

    static constexpr auto commands() {
      return std::array{
          DAVEOS_COMMAND(Console, Echo, "echo", "Log the supplied arguments"),
          DAVEOS_COMMAND(Console, Exit, "exit", "Stop the host program")};
    }

    core::Status init(core::InitStage stage) {
      if (stage == core::InitStage::stage1) {
        I_("Type help or console exit");
      }
      return core::Status::ok;
    }

   private:
    // Echo deliberately accepts any number of tokens.
    core::Status Echo(core::CommandArguments args) {
      for ([[maybe_unused]] auto arg : args) {
        I_("%.*s", static_cast<int>(arg.size()), arg.data());
      }
      return core::Status::ok;
    }

    core::Status Exit() {
      I_("Exiting");
      return scheduler().stop();
    }
  };

  // Passive application state; the stdin reader and the scheduler start in
  // main.
  Platform platform;
  daveos::platform::host::StdioStream stdio;
  Console console;
  daveos::console::Console<Event, Platform, 1> terminal{platform,
                                                        {stdio.stream()}};
}  // namespace app

int main() {
  auto modules = core::ModuleList{&app::console, &app::terminal};
  auto logger = core::make_logger(
      app::platform, core::SubscriberList{app::terminal.subscriber()});
  auto application = core::make_application<app::Event>(
      app::platform, modules, logger,
      core::CommandSourceList{app::terminal.command_source()});
  app::stdio.init();
  const int code = daveos::platform::host::run(application);
  app::stdio.deinit();
  return code;
}
