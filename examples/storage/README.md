# Storage: an SD card and FAT commands

A Nucleo app built only from Tasuki libraries: the UART console (from
generated IO) with the board commands, an SPI SD card, and read-only FAT
commands. It is laid out like your own application would be
([applications spec](../../docs/spec/apps.md)):

| File | What it is |
| --- | --- |
| `app.io.yaml` | The description: the board, the console on `vcp`, and the `sd0` card on SPI1. The card enables `sd`; the app requests `fatfs` for filesystem commands. |
| `card.hpp` | A module probing the SD card, which `app.io.yaml` declares (`sd0`, a generated `storage::sd::SpiCard` on the generated SPI1 controller); it probes the card when dispatch starts and offers `card probe`. |
| `appmain.cpp` | The console, board commands, the card, `storage::Module` (`fs mount`, `fs ls`, `fs read`, `fs unmount`) and the SPI1 interrupt route. |
| `meson.build` | Hands the sources and description to Tasuki and defines the programming targets. |

SD payloads use interrupts, not DMA, so one interrupt handler serves both
boards; the full console example shows the DMA variant.

Only the NUCLEO-H563ZI and NUCLEO-H755ZI-Q support `sd`: configuring for
another board stops with Tasuki's reason (for example `Feature sd is not
supported on nucleo-h533re: no SD fixture or board code`). Wire an SDHC/SDXC
card to SPI1: H563 PA5/PG9/PB5 (SCK/MISO/MOSI), H755 PA5/PA6/PB5, and PD14 as
chip select on both. Initialize the board's vendor submodules as described for
[blinky](../blinky/README.md#boards), then, from the repository root:

```sh
git submodule update --init third_party/fatfs
python3 tools/app.py setup build/storage --app examples/storage    # --board nucleo-h755zi-q
meson compile -C build/storage
meson compile -C build/storage flash      # or flash-openocd, flash-plan
```

On the console (1,000,000 baud), expect `SD card ready: <size> MiB`, then:

```text
fs mount
fs ls
fs read "some file.txt"
fs unmount
```

FatFs mounts read-only unless you pass `fs mount rw`. Create a project with
`python3 tools/app.py new ../my-storage --example storage`, then follow the printed
vendor-package and build commands.
