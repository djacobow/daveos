# Blinky: the smallest Tasuki app on a Nucleo board

A UART console with the standard board commands, and the board's first LED
toggling every 500 ms. It is laid out exactly like your own application
would be ([applications spec](../../docs/spec/apps.md)):

| File | What it is |
| --- | --- |
| `app.io.yaml` | The description: `target:` names the board; `devices:` lists what the app uses (here a console on the board's `vcp` port). Features follow from the devices: `vcp` turns on `uart`. |
| `appmain.cpp` | The application: a module that toggles the generated `led1` signal, the console, the board commands, and `appmain()`, which the board's generated `main()` calls. |
| `meson.build` | Registers the sources as `tasuki-app`, hands them and `app.io.yaml` to Tasuki, and defines `flash`, `flash-openocd` and `flash-plan`. |
| `subprojects/tasuki` | Tasuki. Here, a symlink to this repository; in your project, a wrap. |

Tasuki builds the firmware: it checks the description against the board's own
(`platform/stm32/boards/<board>/board.io.yaml`), generates `io.hpp`
(`gen::Io`), compiles the app against the board, and produces the images,
programming targets and memory report.

To add a task, declare the module next to `Blink`, construct its instance
and pass it alongside `blink` to `board::console::MakeApplication`. The
board supplies the timer, console and standard commands through its
[optional startup helper](../../docs/spec/apps.md#optional-board-console-startup).

## Build it here

With an ARM C/C++20 toolchain with newlib on `PATH` (this repository's is
`tools/external/arm-gnu-toolchain-15.2.rel1-x86_64-arm-none-eabi/bin`), from
the repository root:

```sh
python3 tools/app.py setup build/blinky --app examples/blinky
meson compile -C build/blinky
meson compile -C build/blinky flash-plan     # or flash (CubeProgrammer), flash-openocd
```

`tools/app.py setup` reads the board from `app.io.yaml`, writes a cross file
with the board's CPU flags (so everything in the build, including any code of
your own, is compiled for that core) and runs `meson setup`. `--board` builds
for another board without editing the file; Tasuki stops with a reason if the
board cannot support what the description uses. Tasuki's everyday options
have flags (`--probe-serial <ST-LINK-serial>` names the board's ST-LINK);
pass any other Meson option after `--`.

The firmware is `build/blinky/blinky.elf`, with `.hex` and `.bin` beside it
(copies of Tasuki's outputs). The link map, memory report and every other
artifact's path are in
`build/blinky/build-config.json`.

## Boards

`python3 tools/target.py list` shows every board with its chip, vendor
package, console ports and the features it refuses. The console runs at
**1,000,000 baud, 8N1** on the ST-LINK virtual COM port:

| Board | Console USART | Vendor package | Notes |
| --- | --- | --- | --- |
| `nucleo-h563zi` (default) | USART3, PD8 TX / PD9 RX | STM32CubeH5 | |
| `nucleo-h755zi-q` | USART3, PD8 TX / PD9 RX | STM32CubeH7 | Also programs the M4 image, which completes startup synchronization and sleeps |
| `nucleo-h533re` | USART2, PA2 TX / PA3 RX | STM32CubeH5 | Its STLINK-V3EC's VCP is the probe's `-if01` interface; Linux needs a udev rule for USB ID `0483:3754` |
| `nucleo-h503rb` | USART3, PA4 TX / PA3 RX | STM32CubeH5 | 32 KiB RAM: 1 KiB console output buffers |
| `nucleo-g0b1re` | USART2, PA2 TX / PA3 RX | STM32CubeG0 | Cortex-M0+; build-checked only, never run on hardware |

Initialize the board's vendor package and its CMSIS device and HAL
submodules. For the H5 boards:

```sh
git submodule update --init third_party/STM32CubeH5
git -C third_party/STM32CubeH5 submodule update --init Drivers/CMSIS/Device/ST/STM32H5xx Drivers/STM32H5xx_HAL_Driver
```

For the H755 use `third_party/STM32CubeH7` (`STM32H7xx`), and for the G0B1RE
`third_party/STM32CubeG0` (`STM32G0xx`).

Try `help`, `board led 1 on`, `board button`, `board timer 200000`,
`board stats`, `io signals` and `io read led1` on the console.

## Start your own project from it

From the Tasuki checkout:

```sh
python3 tools/app.py new ../my-device --example blinky
cd ../my-device
# For the default H563 board:
git -C subprojects/tasuki submodule update --init third_party/STM32CubeH5
git -C subprojects/tasuki/third_party/STM32CubeH5 submodule update --init Drivers/CMSIS/Device/ST/STM32H5xx Drivers/STM32H5xx_HAL_Driver
python3 subprojects/tasuki/tools/app.py setup build
meson compile -C build flash-plan
```

The firmware is `build/my-device.elf`. Change `app.io.yaml` for
your board and devices (for a board of your own, see
[Your own board](../../docs/guides/own-board.md)), and add sources to the `tasuki-app` dependency. Your
`meson.build` stays an ordinary Meson project: build your own libraries, use
other subprojects, and hand anything the firmware links to Tasuki with
`meson.override_dependency()` and `app_dependencies`.

The board support supplies a no-heap `_sbrk` and a main stack spanning the RAM
left above static data; see [STM32 memory](../../docs/guides/memory.md) before using
libc formatting.
