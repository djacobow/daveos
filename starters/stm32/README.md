# A small STM32 application

This standalone Meson project runs one periodic Worker and the standard board
commands over the board's UART console, the ST-LINK virtual COM port.
`appmain.cpp` owns the platform, UART console, logger, Application, and
modules. The `daveos-nucleo` dependency supplies configured CubeMX startup,
linker settings, HAL components, and peripheral setup. It uses our pinned HAL
submodules, not ST's board BSP.

## Choose a board

`-Dboard=` takes any DaveOS board: a file name in DaveOS's `targets/boards/`.
NUCLEO-H563ZI is the default. DaveOS checks the name and the features this
starter asks for (`uart`) when you configure, and says what a board cannot do.
To see the boards, run `python3 tools/target.py list` in the DaveOS checkout
(`subprojects/daveos` once it is in place); it prints each board's chip,
vendor package, console ports, default features and fixtures:

| Board | Console USART (ST-LINK VCP) | Vendor package | Notes |
| --- | --- | --- | --- |
| `nucleo-h563zi` (default) | USART3, PD8 TX / PD9 RX | STM32CubeH5 | |
| `nucleo-h755zi-q` | USART3, PD8 TX / PD9 RX | STM32CubeH7 | Also builds the M4 image, which completes startup synchronization and sleeps |
| `nucleo-h533re` | USART2, PA2 TX / PA3 RX | STM32CubeH5 | |
| `nucleo-h503rb` | USART3, PA4 TX / PA3 RX | STM32CubeH5 | 32 KiB RAM: 1 KiB console output buffers |
| `nucleo-g0b1re` | USART2, PA2 TX / PA3 RX | STM32CubeG0 | Cortex-M0+; build-checked only, never run on hardware |

Every console runs at 1,000,000 baud.

## Start with a local checkout

To develop against a local checkout, start from the DaveOS repository root
with an unused destination:

```sh
cp -a starters/stm32 /tmp/my-device
ln -s "$PWD" /tmp/my-device/subprojects/daveos
export PATH="$PWD/tools/external/arm-gnu-toolchain-15.2.rel1-x86_64-arm-none-eabi/bin:$PATH"
cd /tmp/my-device
```

Install Meson, Ninja, Python 3, and an ARM C/C++20 compiler with newlib if needed.
The commands below assume `arm-none-eabi-*` tools are on PATH.
For a published checkout instead of a symlink, run `meson subprojects download`
from the copied project; the wrap revision pins a tested DaveOS commit (see
[Updating the dependency pin](#updating-the-dependency-pin)).

Initialize the board's vendor package (the table above, or the second field
of `target.py list`) and its CMSIS device and HAL submodules in the DaveOS
checkout. For the H5 boards:

```sh
git -C subprojects/daveos submodule update --init third_party/STM32CubeH5
git -C subprojects/daveos/third_party/STM32CubeH5 submodule update --init --recursive Drivers/CMSIS/Device/ST/STM32H5xx Drivers/STM32H5xx_HAL_Driver
meson setup build/arm --cross-file meson/stm32.ini
meson compile -C build/arm
meson compile -C build/arm flash-plan
```

That builds the default NUCLEO-H563ZI; add `-Dboard=nucleo-h533re` or
`-Dboard=nucleo-h503rb` to the setup for the others. For the H755 use
`third_party/STM32CubeH7` with `Drivers/CMSIS/Device/ST/STM32H7xx` and
`Drivers/STM32H7xx_HAL_Driver`, and for the G0B1RE `third_party/STM32CubeG0`
with `Drivers/CMSIS/Device/ST/STM32G0xx` and `Drivers/STM32G0xx_HAL_Driver`,
then configure a fresh build directory:

```sh
meson setup build/h755 --cross-file meson/stm32.ini -Dboard=nucleo-h755zi-q
meson compile -C build/h755
meson compile -C build/h755 flash-plan
```

For an already configured directory, change both `-Dboard` and `-Ddaveos:board`
together; the build rejects mismatches. Other subproject options may be set with
the `-Ddaveos:` prefix. This starter deliberately wires only UART; enabling USB
or networking also requires adding the desired modules and registrations to
`appmain.cpp`, as shown in the full STM32 example. Pass the features to the
subproject (`default_options` in `meson.build`); a board refuses features it
cannot support, with the reason.

## Program and use it

`flash-plan` prints commands without contacting hardware or requiring installed
programming tools. Use `flash-openocd`
for OpenOCD or `flash` for STM32CubeProgrammer. Configure `-Dopenocd=...`,
`-Dcubeprogrammer=...`, and `-Dprobe_serial=...` as needed. H755 flashing includes
both the application and sleeping M4 image.

Open ST-LINK's virtual serial port at **1,000,000 baud, 8N1** (on the
NUCLEO-H533RE's STLINK-V3EC it is the probe's `-if01` interface, and Linux
needs a udev rule for its USB ID `0483:3754`). You should see a
worker tick each second. Try `help`, `board led 1 on`, `board button`,
`board timer 200000`, `board stats`, and `board reset`.

The application image is `build/arm/my-device.elf`, with `.hex`, `.bin`, and `.map`
files alongside it. Board support propagates the CPU/hard-float flags and linker
script. H755's M4 artifacts live under the build's
`subprojects/daveos/platform/stm32/nucleo/nucleo-h755zi-q/CM4/` directory.

Change `worker.hpp` for application behavior. For another Nucleo board, add it
to DaveOS (descriptions in `targets/`, a CubeMX script and a board directory;
see [a different board](../../docs/04-custom-components.md#a-different-board)).
For custom hardware, replace the `daveos-nucleo` dependency with your
startup/linker/peripheral support and supply `board_config.h`; the console
library remains separately reusable. See
[the hardware guide](../../docs/03-hardware-console.md) and
[custom components](../../docs/04-custom-components.md) in the DaveOS repository.

The board support supplies a no-heap `_sbrk` and a main stack spanning the RAM
remaining above static data, subject to a linker minimum-headroom check. Startup
paints the stack for debugging. Generated CubeMX `sysmem.c` is not linked. See
[STM32 memory](../../docs/memory.md) before choosing libc formatting operations;
caller-supplied output buffers alone do not guarantee allocation-free formatting.

## Updating the dependency pin

For a release, commit the framework changes first, then set `revision` in every starter `subprojects/daveos.wrap` file to that
full commit hash (`git rev-parse HEAD`). Commit the pin updates separately and
publish both commits. Rebuild the starters against the selected revision; keep
pins fixed to commits rather than moving branches.

The repository tests both the current checkout and the exact wrap revision.
Use the `--starter-pinned` test lane described in
[testing](../../docs/testing.md#starter-dependency-checks) when updating the pin;
a passing HEAD-consumer build alone does not validate a published starter.
