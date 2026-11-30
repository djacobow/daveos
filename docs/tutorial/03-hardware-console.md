# Blink an LED and read a button

For the default NUCLEO-H563ZI, install the Arm GNU C/C++ toolchain with
newlib and put it on your PATH. From the Tasuki checkout:

```sh
git submodule update --init third_party/STM32CubeH5
git -C third_party/STM32CubeH5 submodule update --init Drivers/CMSIS/Device/ST/STM32H5xx Drivers/STM32H5xx_HAL_Driver
python3 tools/app.py setup build/blinky --app examples/blinky
meson compile -C build/blinky flash-plan
```

This builds `build/blinky/blinky.elf` and prints the [programming commands](../spec/apps.md#app-009).
For another Nucleo, use [Blinky’s board table](../../examples/blinky/README.md#boards)
to choose the vendor package, then pass the board name at setup. For
example, the H533 uses the same H5 package:

```sh
python3 tools/app.py setup build/blinky-h533 --app examples/blinky --board nucleo-h533re
meson compile -C build/blinky-h533 flash-plan
```

## Run it

Connect the Nucleo's ST-LINK USB port. With one probe attached and a
supported OpenOCD installation, program the default H563 build:

```sh
meson compile -C build/blinky flash-openocd
```

Use your board's build directory if different. With STM32CubeProgrammer,
use the `flash` target. For multiple probes, see [programming a specific
board](../guides/programming.md).

The first LED should toggle every 500 ms. Open the ST-LINK virtual serial
port in a terminal at **1,000,000 baud, 8N1**, local echo off. Enter
`help`, then `board button`. The reply includes `BTN1: low` or
`BTN1: high`. Hold the user button and run the command again to see the
level change.

## Make it yours

The blink period and callback are in [appmain.cpp](../../examples/blinky/appmain.cpp).
The console port is selected in [app.io.yaml](../../examples/blinky/app.io.yaml).
[Create your own Blinky project](../../examples/blinky/README.md#start-your-own-project-from-it)
to change either. From there you can [add health and see a crash survive the
reset](06-health-and-updates.md), [add a sensor](05-io.md#add-a-sensor-to-blinky),
[bring up your own board](../guides/own-board.md), or
[try a firmware update](../guides/programming.md#try-a-tcp-firmware-update).
