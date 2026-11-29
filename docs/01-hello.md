# 1. Hello and a periodic task

A module describes its callbacks. A platform supplies time and synchronization.
Application registers modules, runs initialization, and dispatches their work.

The smallest useful program can print once and stop on the host:

```cpp
#include <cstdio>
#include "core/schedule/application.hpp"
#include "platform/host/io.hpp"
#include "platform/host/platform.h"

namespace core = tasuki::core;
namespace host = tasuki::platform::host;

struct Hello : core::Module<Hello> {
  static constexpr const char* name() { return "hello"; }

  static constexpr auto tasks() {
    return std::array{TASUKI_PERIODIC(Hello, Poll, std::chrono::milliseconds{1})};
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
```

This needs no logger or command dispatcher. `Poll` first becomes due 1 ms after
normal dispatch begins. It runs to completion. `host::run` translates Application's
status into a process exit code and prints failures to stderr.

Constructors should store references and metadata. For setup, override
`init(core::InitStage)`: every module finishes stage1 before any begins stage2,
and dispatch begins only after both stages succeed. You do not need an init hook
just to start a periodic task.

[Counter](../examples/counter/README.md) is a complete app of this kind, laid out
as your own project would be, with a fake-time test that advances automatically
without waiting for real time. [examples/hello](../examples/hello/hello.cpp) is
this program with buffered logging; build and run it as an app:

```sh
python3 tools/app.py setup build/hello --app examples/hello
meson compile -C build/hello
./build/hello/subprojects/tasuki/apps/app/hello
```

Next: [logging and commands](02-logging-and-commands.md).
