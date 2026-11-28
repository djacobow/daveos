# 3. A hardware console

Start from [blinky](../examples/blinky/README.md): the smallest DaveOS app on a
Nucleo board, laid out exactly like your own project would be. It is three
files and DaveOS:

- `app.io.yaml` names the board (`target:`) and the devices the app uses;
- `appmain.cpp` is the application;
- `meson.build` hands both to DaveOS, which builds the firmware
  ([apps design](design/apps.md)).

```sh
python3 tools/app.py setup build/blinky --app examples/blinky [--board nucleo-h533re]
meson compile -C build/blinky
meson compile -C build/blinky flash-plan     # or flash, flash-openocd
```

The board's CubeMX code supplies startup, clocks, the LED, button and console
USART; DaveOS's IO checker generates `io.hpp` from the app's description and
the board's. The H755 build also programs the M4 image, which completes boot
synchronization and sleeps.

## Boards, features and fixtures

An app's `target:` names a board (a directory under `platform/stm32/boards/`); DaveOS checks it when
you configure (`tools/target.py`, reading `targets/`). The board says which
chip it carries (`targets/chips/`, which gives the CPU flags, memory and
pins), its LEDs, button and console ports, its default features, what it
cannot support and why, and whether it has an A/B bootloader layout.

Features are components (`uart`, `usb`, `net`, `ssd1306`, `sd`, `ota` and so
on). An app's features follow from its devices (a console on `vcp` needs
`uart`, an SSD1306 needs `ssd1306`), plus any listed in `target.features` for
features no device implies. A feature the board or chip cannot support stops
the configuration with the reason, for example
`Feature net needs ETH; stm32h503rb has none`. A fixture (`target.fixture`,
`targets/fixtures/`) adds what is wired to a test bench, such as the H563's
MCP3425 or the H533's SSD1306. DaveOS's own builds take the same choices as
`-Dboard=`, `-Dfeatures=` and `-Dfixture=`.

`python3 tools/target.py list` shows every board with its chip, vendor
package, console ports, default features, bootloader and fixtures:

| Board | Console | Default features | Status |
| --- | --- | --- | --- |
| NUCLEO-H563ZI | USART3 (PD8/PD9), USB, TCP | uart, usb, health | A/B bootloader and OTA; full HIL suite |
| NUCLEO-H755ZI-Q | USART3 (PD8/PD9), USB, TCP | uart, usb, health | A/B bootloader and OTA; full HIL suite |
| NUCLEO-H533RE | USART2 (PA2/PA3), USB | uart, usb | USB and SSD1306 HIL suite |
| NUCLEO-H503RB | USART3 (PA4/PA3), USB | uart, usb | Same suite, not yet run on this board; no bootloader (32 KiB RAM) |
| NUCLEO-G0B1RE | USART2 (PA2/PA3) | uart | Cortex-M0+; build-checked only |

The [reference](reference.md#build-features) lists every feature and what it
needs; [custom components](04-custom-components.md#a-different-board) shows how
to add a board.

## The console

The description declares the console and its ports; the generated `gen::Io`
owns the port drivers, and the application wires the rest explicitly:

```yaml
devices:
  console: {compatible: daveos/console, port0: vcp}   # add port1: usb for USB
```

```cpp
core::Static<gen::Io> io{platform};  // built at startup, not stored in .data
daveos::console::Console<Event, Platform,
                         std::tuple_size_v<decltype(gen::Io::console_ports)>>
    terminal{platform, io.console_ports};
stm32::Console console{terminal};
stm32::Board<Event> board_commands{platform, LogStatistics};
auto modules = console.modules(io.runtime, board_commands, blink);
auto logger = core::make_logger(platform, console.subscribers());
auto application = core::make_application<Event>(platform, modules, logger,
                                                 console.sources());
```

`daveos::console::Console` runs one console over every byte-stream port the
description gives it (the UART, USB CDC, TCP listeners;
[byte streams](spec/io.md#byte-streams)). `stm32::Console` borrows console
modules; it does not allocate, own hardware, or create a singleton, and
provides their module, subscriber, and source lists. `io.runtime` initializes
the IO the description uses and adds the `io` commands (`io signals`,
`io read`, `io write`, `io scan`); signals such as the board's `led1` are
read and written through `io.signals`.

The library's `stm32::Board<Event>` provides `board led`, `board button`,
`board stats`, `board timer`, `board version`, and `board reset`. Board commands use the configured
board's hardware functions; the scheduler itself knows nothing about LEDs or
console ports.

The console runs at **1 Mb/s, 8N1**, through ST-LINK's virtual serial port
(USART3 or USART2, depending on the board).
The full [STM32 example](../examples/stm32_console/appmain.cpp) adds independently
selected USB and Ethernet/TCP support. Its Meson-generated header selects objects;
registration and shutdown behavior live in the library's Console group. The
[storage example](../examples/storage/README.md) adds an SD card and FAT
commands using only library components.

All long-lived application objects may have file scope. Generated `main()` calls
`appmain()` after peripheral setup. `appmain()` initializes the platform timer,
then calls `application.run()`. Port setup waits for stage1. Stop consoles before
their network service or platform, so outstanding transfers are quiesced first.

See the [board/programming reference](reference.md) for cable connections,
submodule setup, build options, and flashing. See [TODO.md](../TODO.md) for the
precise hardware validation coverage; a successful cross-build is not a hardware test.

## Factory boot images

The full console example ([`examples/stm32_console`](../examples/stm32_console/appmain.cpp),
an app like blinky that composes itself from its features) can boot through
the small CRC-verifying bootloader. With the ARM toolchain on `PATH`, build a
factory image with the `hil` profile (`meson/profiles/hil.ini`: the consoles,
health, networking and OTA, with the bootloader):

```sh
python3 tools/app.py setup build/boot-h563 --app examples/stm32_console --profile hil
meson compile -C build/boot-h563
meson compile -C build/boot-h563 flash-plan
meson compile -C build/boot-h563 flash
```

`subprojects/daveos/apps/app/factory.hex` under that build directory contains the
bootloader, two copies of initial metadata, and confirmed application A linked
at `0x0800A000`. The bootloader reservation is fixed at 32 KiB; each application
slot has 984 KiB. The factory programming targets erase **all main flash** before
programming and verification, clearing any previous images and installation
history while preserving OTP. `flash-openocd` selects OpenOCD instead of
STM32CubeProgrammer; release any existing debug session before using either.

At 1 Mb/s on the ST-LINK UART, expect `Boot slot A (confirmed), CRC verified`
followed by the normal application messages. `board reset` returns through the
bootloader and repeats CRC verification. Bootloader-enabled builds also provide
`boot status` (executing slot and eligibility) and `boot confirm` (explicit,
durable, idempotent confirmation by the running application). The shared health
module confirms automatically after five healthy seconds.
OTA must still be explicitly enabled as described below.

The same build links `stm32-console-b.elf` at `0x0810A000`, reusing the exact
objects compiled for A. It also builds `application.ota`: packaging must reproduce
the independent B binary byte-for-byte using block-local relocation records, or
the build fails. The B binary alone does not make the slot bootable: installation
must verify flash and commit pending metadata. Factory programming still clears
both slots and installs confirmed A; it is not a slot-B update command.

The [pytest HIL suite](testing.md) provisions a factory image before every
selected test, then checks UART/USB/TCP commands, reset recovery and networking.
Use its local board configuration instead of passing port paths to separate
smoke scripts.

## H755 factory boot image

Use the same options with `--board nucleo-h755zi-q` and a separate build directory:

```sh
python3 tools/app.py setup build/boot-h755 --app examples/stm32_console --board nucleo-h755zi-q --profile hil
meson compile -C build/boot-h755
meson compile -C build/boot-h755 flash-plan
```

Its `factory.hex` includes the bootloader, both metadata copies, confirmed M7
application A, and the sleeping M4. Factory programming erases both banks. With
multiple boards attached, set `-Dprobe_serial=<H755-ST-LINK-serial>` before
programming; the H563 and H755 images are not interchangeable.

| Region | Bank 1 | Bank 2 | Size per bank |
| --- | --- | --- | --- |
| Fixed image | Bootloader at `0x08000000` | M4 at `0x08100000` | 128 KiB |
| Metadata | `0x08020000` | `0x08120000` | 128 KiB |
| M7 application | A at `0x08040000` | B at `0x08140000` | 768 KiB |

The bootloader still has a 32 KiB code-size limit; the larger reservation follows
the hardware erase size. OTA changes only the M7 application and metadata; M4 is
factory-updated only. Both boards expose the same boot/OTA commands and package
workflow. IWDG starts in the bootloader and continues through application startup.

H755 runtime journal writes use the inactive bank. Before reclaiming its full
metadata sector, the updater commits and verifies a checkpoint in the executing
bank. If safe checkpoint space is exhausted, the update fails with `full`; the
application decides when to reboot. Boot-time maintenance restores checkpoint
space. Neither runtime updates nor that error reset the application automatically.
See the [STM32 specification](spec/stm32.md) for the persistence rules.

## TCP firmware updates

With `-Dbootloader=true` and the `net` and `ota` features, the example includes an independent
binary OTA listener on **TCP port 1001**. The text console remains on port 1000.
On any console, run `ota enable`, then upload from the host:

```sh
python3 tools/ota.py 192.168.1.207 build/boot-h563/subprojects/daveos/apps/app/application.ota --reboot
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
from a fresh factory image; see [Testing](testing.md).

Without `-Dbootloader=true`, the example retains its standalone linker layout
and normal programming behavior.

Next: [custom components](04-custom-components.md).

The H563 demo starts IWDG before clock/peripheral initialization and feeds it
only after heartbeat and repeating-task progress checks pass. `health status`,
`health fault`, and `health clear` inspect health and retained diagnostics.
An early-warning interrupt saves the interrupted frame before the watchdog
resets the CPU. With a debugger attached it breaks first; resume past the
breakpoint to allow the reset. Masked interrupts can prevent capture, but do
not prevent the watchdog reset. H755 also starts IWDG before initialization
and checks task progress, but its IWDG has no early-warning interrupt. It can
retain a detected health failure before reset, but not a frame from an arbitrary hang.

Both boards link assembly HardFault, MemManage, BusFault and
UsageFault handlers, using the same reserved stack and retained record. Startup
enables the configurable fault exceptions. CubeMX's C fallback handlers are
weak through its preserved USER CODE block. Capture never logs from exception
context; startup reports the fault name, CFSR/HFSR, stack pointer and available
PC/LR/xPSR. Resume past the debugger breakpoint to reset.

The HIL fault tests independently inject all four CPU faults and verify retained
frames, status registers and recovery. They build and program matching firmware
before using GDB; see [Testing](testing.md).

Both board selections provide `health status`, `health fault`, `health clear`,
and `health crc "123456789"` (expected CRC `cbf43926`). H755 supports IWDG1 health monitoring and retained M7 fault reports, with the
boot/OTA commands enabled by `bootloader=true`. Its IWDG has no early-warning
frame capture. H755 OTP support remains unimplemented.
