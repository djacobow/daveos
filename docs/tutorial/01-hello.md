# 1. Hello and a periodic task

This step runs a Tasuki program on your computer: no board, no ARM toolchain.

## How a Tasuki app fits together

An app is a small Meson project of your own. Tasuki is a subproject inside
it, and builds your code into a program (on your computer) or firmware (for
a board):

```text
your app                          Tasuki (subprojects/tasuki)
  hello.cpp       your code   ─┐
  app.io.yaml     the target   ├─► libraries + platform ─► build/hello/hello
  meson.build     boilerplate ─┘                           (or firmware .elf)
```

`app.io.yaml` names the target: here `platform: host`, the real-time host
platform; for a board, the board and its devices. `tools/app.py setup`
reads it and configures the build. Inside the program, three things matter:

- a **module** describes its work as callbacks (tasks, and later commands
  and events);
- a **platform** supplies time and synchronization (the host, a fake clock
  for tests, or an STM32 board);
- an **Application** registers the modules, initializes them, and runs
  their work until something stops it.

## The program

[`examples/hello/hello.cpp`](../../examples/hello/hello.cpp) prints once and
stops:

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
```

`Poll` is a [periodic task](../../PROJECT.md#core-032): it first becomes due 1 ms after the Application
starts running, and runs to completion each time. Here it stops the
Application the first time. `host::run` turns the Application's result into
the process's exit code and prints any failure to stderr. There is no logger
or command dispatcher in this app.

## Build and run it

You need Meson (1.3 or newer), Ninja, Python 3 and a C++20 compiler (the
README's [install commands](../../README.md#on-your-computer) set them up).
From the repository root:

```sh
python3 tools/app.py setup build/hello --app examples/hello
meson compile -C build/hello
./build/hello/hello
```

Setup prints `Features: none` (a host app needs none) and Meson's configure
output. Running the program prints

```text
Hello, Tasuki!
```

and exits with status 0 (`echo $?`).

## Change a task and test it

A Tasuki task shares the scheduler's stack with the other callbacks. Put one
bounded piece of work in each invocation and return so the scheduler can run
the next due task. Interrupts can still arrive and schedule further work.

[Create your own Counter project](../../examples/counter/README.md#start-your-own-project-from-it).
Change its tick from 1 ms to 5 ms and check your prediction with the fake
clock. After that, try [adding a console command](02-logging-and-commands.md)
on your computer or [blinking a board LED](03-hardware-console.md).
