# 3. A hardware console

This is the step from your computer to a board. Steps 1 and 2 needed only a
C++ compiler; from here you also need:

- **The Arm GNU toolchain** (`arm-none-eabi-gcc`; CI and the HIL benches use 15.2) on `PATH`;
- **a supported Nucleo board** with its ST-LINK connected over USB
  (`python3 tools/target.py list` names them; [Boards](../guides/boards.md)
  gives each one's console pins and cables);
- **the board's vendor submodules**: `git submodule update --init` for its
  `third_party/STM32Cube*` package (the boards guide lists which);
- **OpenOCD or STM32CubeProgrammer** to program it
  ([Programming STM32 boards](../guides/programming.md)), and a serial
  terminal at 1,000,000 baud for the console.

`flash-plan` below needs no board: it prints the programming commands, so
you can check a build before any hardware is attached.

Start from [blinky](../../examples/blinky/README.md): the smallest Tasuki app on a
Nucleo board, laid out exactly like your own project would be. It is three
files and Tasuki:

- `app.io.yaml` names the board (`target:`) and the devices the app uses;
- `appmain.cpp` is the application;
- `meson.build` hands both to Tasuki, which builds the firmware
  ([applications spec](../spec/apps.md)).

```sh
python3 tools/app.py setup build/blinky --app examples/blinky [--board nucleo-h533re]
meson compile -C build/blinky
meson compile -C build/blinky flash-plan     # or flash, flash-openocd
```

After `flash` (or `flash-openocd`), the board's first LED toggles every 500 ms,
and the ST-LINK's virtual COM port (`/dev/serial/by-id/usb-STMicroelectronics_STLINK-*-if02`
on Linux) answers `help` with the board commands. `build/blinky/blinky.elf`
is the firmware.

The board's CubeMX code supplies startup, clocks, the LED, button and console
USART; Tasuki's IO checker generates `io.hpp` from the app's description and
the board's.

This guide explains Tasuki's hardware features (the console, health
monitoring, A/B boot and firmware updates) on their own terms. They are the
same code on every board; [what each board supports](#what-each-board-supports)
says where each one runs.

## Boards, features and fixtures

Three separate things decide what a build contains:

- **The board** (`target: {board: ...}`, a directory under
  `platform/stm32/boards/`) is the hardware: which chip it carries
  (`targets/chips/`, which gives the CPU flags, memory and pins), its LEDs,
  button and console ports, what it cannot support and why, and whether it
  has an A/B flash layout. It does not choose features. Tasuki checks it when you
  configure (`tools/target.py`, reading `targets/`).
- **Features** are components (`uart`, `usb`, `net`, `health`, `ssd1306`,
  `sd`, `ota` and so on). An app's features follow from its devices (a console
  on `vcp` needs `uart`, an SSD1306 needs `ssd1306`, an SD card needs `sd`),
  plus any listed in `target.features` for features no device implies, plus
  any `tools/app.py --features` adds for one build. Setup prints each one and
  why it is there. A feature the board or chip cannot support stops the
  configuration with the reason, for example `Feature net needs ETH;
  stm32h503rb has none`.
- **A fixture** (`target.fixture`, `targets/fixtures/`) adds what is wired to
  a particular test bench, such as an MCP3425 on one board or an SSD1306 on
  another. Your own app usually lists its devices instead; fixtures are for
  Tasuki's test benches, and you can skip them until you test on one.

Tasuki's own builds, which are for developing Tasuki rather than running on a
board, take the same choices as `-Dboard=`, `-Dfeatures=` (the whole list)
and `-Dfixture=`. [Features and fixtures](../guides/features.md) explains
choosing them, and the [targets specification](../spec/targets.md#the-features)
lists every feature and what it needs; [custom components](04-custom-components.md#a-different-board)
shows how to add a board.

### What each board supports

`python3 tools/target.py list` shows every board with its chip, vendor
package, console ports, bootloader, fixtures and the features it refuses. In
summary:

| Board | Console ports | Health | A/B boot and OTA | Ethernet | SD card | OTP | Tested on hardware |
| --- | --- | --- | --- | --- | --- | --- | --- |
| NUCLEO-H563ZI | USART3 (PD8/PD9), USB, TCP | yes, with early-warning capture | yes | yes | yes (bench reader on SPI1) | yes: the chip's user OTP (`otp`), or the emulator (`otp-emulator`) | full HIL suite |
| NUCLEO-H755ZI-Q | USART3 (PD8/PD9), USB, TCP | yes, no early warning | yes (the M4's image is fixed) | yes | yes (bench reader on SPI1) | none: the part has no user OTP | full HIL suite |
| NUCLEO-H533RE | USART2 (PA2/PA3), USB | yes, with early-warning capture | no layout yet | no (no ETH) | no board code | yes: the chip's user OTP (`otp`) | USB console, health, SSD1306 and read-only OTP suite |
| NUCLEO-H503RB | USART3 (PA4/PA3), USB | yes, with early-warning capture | no, by decision (too small) | no (no ETH) | no board code | yes: the chip's user OTP (`otp`) | the same suite, not yet run on the board |
| NUCLEO-G0B1RE (Cortex-M0+) | USART2 (PA2/PA3) | not yet | no | no (no ETH) | no | no adapter (the part has 1 KiB of OTP) | build-checked only |

Two boards carry extra hardware worth knowing about. The NUCLEO-H755ZI-Q is
dual-core: the Cortex-M7 runs the application, and every image also
programs a small Cortex-M4 image that completes boot synchronization and
sleeps. On the test benches, fixtures add what is wired to each board (an
MCP3425 and an SD reader on the H563's, an NCA9555, an SSD1306, an SD
reader and a loopback wire on the H755's, an SSD1306 on the H503's and
H533's; see
`targets/fixtures/`).

## The console

The description declares the console and its ports; the generated `gen::Io`
owns the port drivers, and the application wires the rest explicitly:

```yaml
devices:
  console: {compatible: tasuki/console, port0: vcp}   # add port1: usb for USB
```

```cpp
core::Static<gen::Io> io{platform};  // built at startup, not stored in .data
tasuki::console::Console<Event, Platform,
                         std::tuple_size_v<decltype(gen::Io::console_ports)>>
    terminal{platform, io.console_ports};
stm32::Console console{terminal};
stm32::Board<Event> board_commands{platform, LogStatistics};
auto modules = console.modules(io.runtime, board_commands, blink);
auto logger = core::make_logger(platform, console.subscribers());
auto application = core::make_application<Event>(platform, modules, logger,
                                                 console.sources());
```

`tasuki::console::Console` runs one console over every byte-stream port the
description gives it (the UART, USB CDC, TCP listeners;
[byte streams](../spec/io.md#byte-streams)). `stm32::Console` borrows console
modules; it does not allocate, own hardware, or create a singleton, and
provides their module, subscriber, and source lists. `io.runtime` initializes
the IO the description uses and adds the `io` commands (`io signals`,
`io read`, `io write`, `io scan`); signals such as the board's `led1` are
read and written through `io.signals`.

The library's `stm32::Board<Event>` provides `board led`, `board button`,
`board stats`, `board timer`, `board version`, and `board reset`. Board
commands use the configured board's hardware functions; the scheduler itself
knows nothing about LEDs or console ports.

The UART console runs at **1 Mb/s, 8N1**, through ST-LINK's virtual serial
port (whichever USART the board wires to it; see the table above). The full
[console example](../../examples/stm32_console/appmain.cpp) adds independently
selected USB and Ethernet/TCP ports, health, A/B boot and updates, the bench's
devices and SD diagnostics, each by feature; its Meson-generated header
selects objects, and registration and shutdown behavior live in the library's
Console group. The [storage example](../../examples/storage/README.md) adds an
SD card and FAT commands using only library components.

All long-lived application objects may have file scope. Generated `main()` calls
`appmain()` after peripheral setup. `appmain()` initializes the platform timer,
then calls `application.run()`. Port setup waits for stage1. Stop consoles before
their network service or platform, so outstanding transfers are quiesced first.

See [Boards](../guides/boards.md) for cable connections and submodule setup,
[Features and fixtures](../guides/features.md) for build options, and
[Programming STM32 boards](../guides/programming.md) for flashing. See [TODO.md](../../TODO.md) for the
precise hardware validation coverage; a successful cross-build is not a hardware test.

## Health: watchdog and retained faults

The `health` feature (`watchdog::HealthModule`, bound to the board's hardware
as `stm32::Health`) starts the independent watchdog (IWDG) before clock and
peripheral initialization and feeds it only after heartbeat and
repeating-task progress checks pass. `health status`, `health fault`, and
`health clear` inspect health and retained diagnostics, and
`health crc "123456789"` checks the hardware CRC against software (expected
`cbf43926`).

Every health build links assembly HardFault, MemManage, BusFault and
UsageFault handlers that share a reserved stack and a retained fault record,
which survives the reset. Startup enables the configurable fault exceptions;
CubeMX's C fallback handlers stay weak through its preserved USER CODE block.
Capture never logs from exception context: at the next startup the
application reports the fault name, CFSR/HFSR, stack pointer and the
available PC/LR/xPSR. With a debugger attached, capture stops at a breakpoint
after saving the record; resume past it to let the reset happen.

How much a watchdog hang leaves behind depends on the chip's IWDG:

- **With an early-warning interrupt** (the H5 parts: H563, H533, H503), the
  interrupt saves the interrupted frame before the watchdog resets the CPU,
  so a hang is retained with where it happened. Masked interrupts can prevent
  the capture, but not the reset.
- **Without one** (the H755's IWDG1), the application still retains a health
  failure it detected itself (a task that stopped making progress) before the
  reset, but not a frame from an arbitrary hang.

The HIL suites inject CPU faults and hangs and check the retained records and
recovery (on the H563 and H755 through GDB, on the small boards through
OpenOCD); see [Testing](../guides/testing.md).

## A/B boot and factory images

With `-Dbootloader=true`, an app's firmware boots through a small
CRC-verifying bootloader that chooses between two application slots, A and
B, recorded in redundant metadata. Each board's layout follows from its
chip's flash geometry and the board's policy (bootloader reservation, any
fixed images; [flash layouts](../spec/targets.md#flash-layouts)); the
[layouts](#layouts) below list them. The console example builds a factory
image with its `hil` variant (`examples/stm32_console/hil.io.yaml`: the
consoles, health, networking and OTA, with the bootloader), on any board with a
layout:

```sh
python3 tools/app.py setup build/boot --app examples/stm32_console/hil.io.yaml --board <board>
meson compile -C build/boot
meson compile -C build/boot flash-plan
meson compile -C build/boot flash
```

`factory.hex` at the top of that build directory contains
the bootloader, two copies of initial metadata, confirmed application A, and
any fixed images. The factory programming targets erase **all main flash**
before programming and verification, clearing any previous images and
installation history (but not OTP, where the chip has it). `flash-openocd`
selects OpenOCD instead of STM32CubeProgrammer; release any existing debug
session before using either. With several boards attached, set up the build
with `--probe-serial <ST-LINK serial>`; images for different boards are not
interchangeable.

At 1 Mb/s on the ST-LINK UART, expect `Boot slot A (confirmed), CRC verified`
followed by the normal application messages. `board reset` returns through the
bootloader and repeats CRC verification. Bootloader builds also provide
`boot status` (executing slot and eligibility) and `boot confirm` (explicit,
durable, idempotent confirmation by the running application). The health
module confirms automatically after five healthy seconds. The IWDG starts in
the bootloader and continues through application startup.

The same build links `stm32-console-b.elf` at slot B, reusing the exact
objects compiled for A. It also builds `application.ota`: packaging must
reproduce the independent B binary byte-for-byte using block-local relocation
records, or the build fails. The B binary alone does not make the slot
bootable: installation must verify flash and commit pending metadata. Factory
programming still clears both slots and installs confirmed A; it is not a
slot-B update command.

The [pytest HIL suite](../guides/testing.md) provisions a factory image before every
selected test, then checks UART/USB/TCP commands, reset recovery and networking.
Use its local board configuration instead of passing port paths to separate
smoke scripts.

### Layouts

Boards with a layout today are the NUCLEO-H563ZI and the NUCLEO-H755ZI-Q
(`python3 tools/target.py list` shows each board's).

**NUCLEO-H563ZI** (2 MiB, 8 KiB sectors): the bootloader's 32 KiB at
`0x08000000`, application A at `0x0800A000` and B at `0x0810A000`, 984 KiB
each.

**NUCLEO-H755ZI-Q** (two 1 MiB banks, 128 KiB sectors): factory programming
erases both banks, and the image includes the sleeping M4.

| Region | Bank 1 | Bank 2 | Size per bank |
| --- | --- | --- | --- |
| Fixed image | Bootloader at `0x08000000` | M4 at `0x08100000` | 128 KiB |
| Metadata | `0x08020000` | `0x08120000` | 128 KiB |
| M7 application | A at `0x08040000` | B at `0x08140000` | 768 KiB |

The bootloader still has a 32 KiB code-size limit; the larger reservation
follows the erase size. Updates change only the M7 application and metadata;
the M4 is factory-updated only. With 128 KiB sectors, runtime journal writes
use the inactive bank: before reclaiming its full metadata sector, the
updater commits and verifies a checkpoint in the executing bank. If safe
checkpoint space is exhausted, the update fails with `full`; the application
decides when to reboot, and boot-time maintenance restores checkpoint space.
Neither runtime updates nor that error reset the application automatically.
See the [STM32 specification](../spec/stm32.md) for the persistence rules.

## TCP firmware updates

With `-Dbootloader=true` and the `net` and `ota` features (so on a board with
both Ethernet and an A/B layout), the console example includes an independent
binary OTA listener on **TCP port 1001**. The text console remains on port
1000. On any console, run `ota enable`, then upload from the host:

```sh
python3 tools/ota.py 192.168.1.207 build/boot/application.ota --reboot
```

Use the board's current DHCP address from `net status`. The running image must
be confirmed. The package works in either direction: the updater erases and
programs the inactive slot while normal application tasks continue, verifies
its CRC by reading flash, then commits it as a pending installation. The script
polls readiness and sends one checked chunk at a time. `--reboot` requests a
delayed application reset only after successful installation; omit it to keep
the current application running. This does not confirm the new image.

After the trial boots, inspect `boot status`; health-based confirmation takes
five seconds. `boot confirm` remains an explicit bring-up override.
A reset before confirmation rejects that trial and returns to the other valid,
confirmed image. `ota status` reports progress; `ota disable` closes the listener
and aborts unfinished work. Updates start disabled after every reset. Disconnecting
mid-upload discards progress: a new connection restarts from the beginning.
UART and USB remain text-only console ports.

The HIL OTA test checks CRC rejection, disconnect abort, bidirectional uploads,
concurrent TCP timers, reboot and automatic health-based confirmation. It starts
from a fresh factory image; see [Testing](../guides/testing.md).

Without `-Dbootloader=true`, the example keeps its standalone linker layout
and normal programming behavior.

Next: [custom components](04-custom-components.md).
