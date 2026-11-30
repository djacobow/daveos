# Health, faults and updates

A product has to survive its own bugs. Tasuki's board support adds a
watchdog that feeds only while the application makes progress, a fault
record that survives the reset, and A/B images that roll back a bad update.
This tutorial adds health to your Blinky project, then crashes and hangs it
on purpose to see what is kept.

You need the [standalone Blinky project](../../examples/blinky/README.md#start-your-own-project-from-it)
from [the board tutorial](03-hardware-console.md), on an H5 or H7 board.

## What each board supports

`python3 tools/target.py list` shows every board with what it supports and
the reason for anything it refuses. In summary:

| Board | Console ports | Health | A/B boot and updates | Ethernet | SD card | OTP | Run on hardware |
| --- | --- | --- | --- | --- | --- | --- | --- |
| NUCLEO-H563ZI | USART3, USB, TCP | yes, with early warning | yes | yes | bench reader on SPI1 | the chip's, or an emulator | the full HIL suite |
| NUCLEO-H755ZI-Q | USART3, USB, TCP | yes, no early warning | yes (the M4's image is fixed) | yes | bench reader on SPI1 | none on the part | the full HIL suite |
| NUCLEO-H533RE | USART2, USB | yes, with early warning | no layout in Tasuki's board; [tasuki-app](https://github.com/djacobow/tasuki-app)'s own board has one | no | no board code; tasuki-app's board has a reader | the chip's | the small-board suite and read-only OTP |
| NUCLEO-H503RB | USART3, USB | yes, with early warning | no: 128 KiB is too small | no | no | the chip's | the small-board suite, except the display |
| NUCLEO-G0B1RE | USART2 | not yet | no | no | no | none | not yet |

[TODO.md](../../TODO.md) records exactly what has been checked on hardware;
a successful cross-build is not a hardware test.

## Add health

In your project's `app.io.yaml`, turn the feature on (no device implies it):

```yaml
target: {board: nucleo-h563zi, features: [health]}
```

In `appmain.cpp`, include the board's health module beside the others:

```cpp
#include "platform/stm32/boards/health.hpp"
#include "util/version_stamp.h"
```

Construct it after `blink`, hand it to the application, and start it from
the board's early hook, which `main()` calls before clocks and peripherals
are set up:

```cpp
  tasuki::platform::stm32::Health<Event> health{
      board::console::platform, tasuki::build::kApplicationVersion};
  auto application = board::console::MakeApplication(blink, health);
}  // namespace app

extern "C" void app_early_init() {
  app::health.early(app::application.scheduler());
}
```

Rebuild, program the board and open the console as before. `health status`
reports `Watchdog running`, and `health fault` reports `No retained failure`.

The watchdog (the chip's IWDG) now starts before the clocks. Health feeds
it only after its heartbeat task and every repeating task have run on time,
so a stuck task resets the board.

## Crash it

Give `Blink` two commands that go wrong on purpose:

```cpp
  static constexpr auto commands() {
    return std::array{
        TASUKI_COMMAND(Blink, Crash, "crash", "Run an undefined instruction"),
        TASUKI_COMMAND(Blink, Hang, "hang", "Never return")};
  }

  core::Status Crash() { __builtin_trap(); }

  core::Status Hang() {
    for (;;) {
      __asm volatile("");  // a loop with no side effects is undefined behavior
    }
  }
```

Rebuild and program it. Programming leaves the chip's debug mode on, and
with it on, the fault handlers stop at a breakpoint for a debugger instead
of resetting. So unplug the board's USB cable and plug it back in once before
you go on (a debugger session, if you open one, turns debug mode on again).

Enter `blink crash`. The undefined instruction raises a usage fault. Its
handler saves the fault, the registers and where it happened into RAM that
startup does not clear, and resets the board. Nothing is logged from the
handler itself; the first lines after the reset report it:

```text
W health.init           : Retained failure: usage_fault core.exception status health_failed
W health.init           : CFSR=00010000 HFSR=00000000 SP=2009fa60
W health.init           : Frame PC=08000906 LR=08000881 xPSR=69000000
```

`health fault` repeats the record until `health clear` forgets it or a new
failure replaces it. `CFSR=00010000` is the usage fault's
undefined-instruction bit, and the frame's PC is the instruction that
faulted. To find its line:

```sh
arm-none-eabi-addr2line -fC -e build/my-blinky.elf 0x08000906
```

Every health build has these handlers for the hard, memory, bus and usage
faults.

## Hang it

Enter `blink hang`. The command never returns, so no task runs and health
stops feeding the watchdog, and soon after the board resets:

- **On the H5 boards**, the watchdog's early-warning interrupt saves where
  the CPU was before the reset. `addr2line` on the frame's PC names the loop
  in `Blink::Hang()`:

  ```text
  W health.init           : Previous reset: IWDG
  W health.init           : Retained failure: iwdg_early_warning . status timeout
  W health.init           : CFSR=00000000 HFSR=00000000 SP=2009fa60
  W health.init           : Frame PC=080005fa LR=08000881 xPSR=69000000
  ```
- **On the H755**, whose watchdog has no early warning, the reset happens
  but nothing records where. Health still records the failures it detects
  itself, such as a repeating task that stops running.

## Updates that roll back

With the bootloader (`target.bootloader: true`, on a board with an A/B
layout), the build makes a factory image with the bootloader and slot A,
and an update package for the other slot. An update installs into the slot
that is not running and boots once as a trial; health confirms it after
five healthy seconds. A trial that crashes or hangs before then is not
confirmed, so the next reset returns to the image that was.

The application glue for this (the `boot` and `ota` modules) lives with the
examples for now:

- [Try a TCP firmware update](../guides/programming.md#try-a-tcp-firmware-update)
  on a NUCLEO-H563ZI with Tasuki's full console.
- [tasuki-app](https://github.com/djacobow/tasuki-app) is a product on a
  board of its own that installs updates from an SD card; copy its `src/boot.hpp`
  and `src/ota.hpp` to add them to your app.

The [services specification](../spec/services.md#bootloader-ota-and-reliability-services)
gives the rules: image eligibility, interrupted installs and rollback.
