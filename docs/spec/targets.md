# Targets

Part of the [specifications](README.md). The rationale, the alternatives
considered and the phased plan are in [the targets design](../design/targets.md).

A target is what a build runs on. Tasuki describes it in layers, each written
once and naming only what it adds:

| Layer | Example | Owns | Where |
| --- | --- | --- | --- |
| Family | `stm32h5` | Platform adapter, vendor package, programmer | `targets/families/<family>.yaml` |
| Chip | `stm32h533re` | Cores, CMSIS define, flash and RAM, peripherals, pins, MCU binding | `targets/chips/<chip>.yaml` |
| Board | `nucleo-h533re` | Chip, LEDs and button, console ports, features, bootloader policy, board code | `platform/<vendor>/boards/<board>/board.yaml` |
| Fixture | `bench-h755` | A board plus what is wired to it | `targets/fixtures/<fixture>.yaml` |

Features (`targets/features.yaml`) state what they need from a target. An
application's [`target:` section](apps.md#the-target-section) selects a board,
fixture and features.

## Contents

- [Description files](#description-files)
- [Families](#families)
- [Chips](#chips)
- [Boards](#boards)
- [Board builds](#board-builds)
- [Flash layouts](#flash-layouts)
- [Fixtures](#fixtures)
- [Features](#features)
- [Resolution](#resolution)
- [Tools and generated outputs](#tools-and-generated-outputs)

## Description files

- Descriptions use the IO layer's strict YAML subset and units
  ([IO descriptions](io.md)). Each starts with `schema: tasuki-<kind>/1`.
- Unknown keys are errors. Every problem found is reported, with its file and
  line, before the build is configured.
- A description's name must match its file name (families, chips, fixtures)
  or its directory name (boards).
- Cross-references are checked: a chip's family, a board's chip, a fixture's
  board, every feature a board names, and every board a feature names must
  exist.
- Adding a board, or a chip of a known family, is adding files. Shared Meson,
  C++ and test tables must not list boards or chips.

## Families

```yaml
schema: tasuki-family/1
family: stm32h5
platform: platform/stm32/families/stm32h5  # platform adapter, CMSIS and HAL Meson files
vendor: third_party/STM32CubeH5
programmer: stm32h5             # tools/flash.py --family
```

All four keys are required. A new family needs new platform code; nothing
else about a family is configured.

## Chips

```yaml
schema: tasuki-chip/1
chip: stm32h533re
family: stm32h5
cores:
  main: {cpu: cortex-m33, fpu: fpv5-sp-d16, max_clock: 250 MHz}
cmsis: {define: STM32H533xx}
memory:
  flash: {base: 0x08000000, size: 512 KiB, banks: 2, sector: 8 KiB,
          program_unit: 16 bytes, operation_timeout: 1 s}
  ram:
    - {name: sram, base: 0x20000000, size: 272 KiB}
peripherals: [I2C1, USART2, USB_DRD_FS, IWDG, TIM2, OTP]   # abridged
pins: [PA0-PA15, PB0-PB8, PB10, PB12-PB15, PC0-PC15, PD2, PH0-PH1]
io:                              # the MCU binding the IO checker reads
  compatible: st/stm32h533re
  driver: {type: tasuki::platform::stm32::Gpio, header: platform/stm32/gpio.hpp, init: "{}"}
  gpio: {line: immediate, switchable: true, open_drain: true, readback: true, glitch_free: true}
```

- `cores` must contain `main`, the application core; other cores are named
  by a board's bootloader policy. `cpu` is one of `cortex-m0plus`,
  `cortex-m4`, `cortex-m7`, `cortex-m33`; `fpu` is one of `none`,
  `fpv4-sp-d16`, `fpv5-sp-d16`, `fpv5-d16`. They give the compiler flags and
  float ABI.
- `cmsis.define` selects the device header (`STM32H533xx` gives
  `stm32h533xx.h`).
- `memory.flash`: 1 or 2 banks, and the size must be whole sectors in each
  bank. The flash layout rule reads it.
- `peripherals` lists instance names that features can require (`ETH`,
  `IWDG`, `OTP`). List a peripheral only when the chip has it and its family
  has an adapter for it. Code still tests peripheral presence through CMSIS
  (`#if defined(I2C3)`).
- `io`, when present, is the MCU binding for IO descriptions, and its
  `compatible` must be `st/<chip>`. The build and the IO checker share one
  model of each chip.

## Boards

A board is one directory: a Tasuki board's is
`platform/<vendor>/boards/<board>/`, and an app may keep its own board's in
its own project ([an app's own board](apps.md#an-apps-own-board)). It holds
`board.yaml`, `board.io.yaml` (required), the board's CubeMX script
(`cubemx.txt`) and its code.

```yaml
schema: tasuki-board/1
board: nucleo-h533re
chip: stm32h533re
leds:
  - {name: LD2, pin: PA5, active: high}
button: {name: B1, pin: PC13, active: high}
console:
  vcp: {instance: USART2, tx: PA2, rx: PA3}   # the ST-LINK virtual COM port
  usb: {instance: USB_DRD_FS}
features:
  unsupported:
    sd: no SD fixture or board code
bootloader: false                # or a policy mapping, below
build: {...}                     # see Board builds
```

- `leds`, `button`, `bootloader` and `build` are required. `active` is
  `high` or `low`.
- Console ports: every board names its ST-LINK UART port `vcp`. The H5
  bootloader logs on it when it is USART1, USART2 or USART3.
- `board.io.yaml` describes the board's buses and parts. Buses that only an
  app's or fixture's devices use are `optional`; a part soldered to the board
  (a product board's display) is not, and turns on its features for every
  app on the board ([features from devices](apps.md#features-from-devices)).
- A board does not choose features: which to use is the app's decision.
  Each entry under the optional `features.unsupported` refuses that feature
  on this board, with the reason given. `features.default` is an error.
- `bootloader: false` means the board has no A/B layout, so it refuses
  `-Dbootloader=true` and every feature that needs a bootloader.
  `bootloader: true` is an error: an A/B board gives a policy mapping, which
  the [flash layout rule](#flash-layouts) reads:

  ```yaml
  bootloader:
    reservation: 32 KiB      # bootloader code-size limit (required)
    product: 0x563           # package product ID (required)
    otp_emulator: 8 KiB      # bank-B OTP emulator sector (optional)
    second_core: m4          # a second core's fixed image at bank B's start (optional)
  ```

  `second_core` must name one of the chip's cores.

## Board builds

A board's code is built from the `build:` section of its `board.yaml`. Paths
are relative to the board directory:

```yaml
build:
  hal: [cortex, icache, rcc, rcc_ex, flash, flash_ex, gpio, dma, dma_ex, pwr, pwr_ex, exti,
        uart, uart_ex]                 # the family's HAL components main.c needs
  sources: [Core/Src/main.c, Core/Src/stm32h5xx_it.c, Core/Src/stm32h5xx_hal_msp.c,
            Core/Src/syscalls.c, console.cpp]
  includes: [., Core/Inc]
  startup: startup_stm32h533xx.s       # required; the bootloader uses it too
  linker_script: STM32H533xx_FLASH.ld  # required
  system_source: Core/Src/system_stm32h5xx.c   # optional; its vector-table line is patched
  features:                            # parts added when a feature is selected
    usb: {hal: [pcd, pcd_ex, ll_usb], sources: [usb/usb_device.c], includes: [usb]}
```

- Every listed file and directory must exist, and every feature named under
  `features` must be known.
- A feature part takes the same `hal`, `sources`, `includes` and `defines`
  keys as the base part.
- The resolved build is the startup file, the base part, then each selected
  feature's part. Defines apply to the whole firmware.
- The chip's memory map reaches C and C++ as `TASUKI_FLASH_BASE`,
  `TASUKI_FLASH_SIZE`, `TASUKI_FLASH_BANK_SIZE`, `TASUKI_FLASH_SECTOR_SIZE`,
  `TASUKI_RAM_BASE` and `TASUKI_RAM_END` (the first RAM region), so family
  code names no part's numbers (`platform/stm32/families/stm32h5/memory_map.h`).
- `platform/stm32/boards/meson.build` is the one recipe for every board. It
  adds what every board of a family gets: the family's platform library, HAL
  driver and fault handlers, the console, and the Tasuki dependency of each
  selected feature (the USB console, the Ethernet driver). A HAL component
  the family does not provide is a configure error.
- What a description cannot say goes in an optional `meson.build` in a
  Tasuki board's directory. The recipe runs it after resolving the
  description, and it may add to `board_sources`, `firmware_deps` and
  `firmware_images`. An app's own board has none; its code reaches the
  recipe as dependencies ([an app's own board](apps.md#an-apps-own-board)).

## Flash layouts

An A/B layout is computed from three inputs:

| Input | Belongs to |
| --- | --- |
| Flash base, size, banks, sector size, programming unit, operation timeout | The chip (`memory.flash`) |
| Bootloader reservation, product ID, OTP-emulator size, second-core image | The board's `bootloader:` policy |
| The scheme | The rule below (`boot_layout()` in `tools/tasuki_io/targets.py`) |

The rule:

1. The chip must have two banks; a single-bank split is not built.
2. The bootloader area is the reservation rounded up to whole sectors.
3. Each bank holds a metadata sector after that area, then one image slot
   running to the end of the bank.
4. Bank B's leading area, the same size as the bootloader area, holds the
   OTP emulator or the second core's image (one sector). Each must fit in it.

`tools/target.py check` applies the rule to every board with a policy and
reports a layout that cannot work. `tools/boot_layout.py --board <board>`
writes `layout.json` (with the flash base, bank size and RAM range, which
`tools/factory.py` checks images against), `layout.h` and the linker
scripts. A board on the same chip gets the same layout by reusing the
policy.

The bootloader is a family program, `apps/bootloader/stm32h5/`, for every
H5 board with a policy, Tasuki's or an app's: the board supplies its startup
and system files and its log UART. A board needing its own bootloader keeps
it in `apps/bootloader/<board>/` (the dual-core NUCLEO-H755ZI-Q).

## Fixtures

A fixture is a board plus what is attached to it on a test bench:

```yaml
schema: tasuki-fixture/1
fixture: bench-h755
board: nucleo-h755zi-q
io: bench-h755.io.yaml        # optional: the attached devices (an IO description)
has: [sd-card, ethernet]      # optional: facts no binding expresses
```

```yaml
# bench-h755.io.yaml
schema: tasuki-io/1
devices:
  exp0: {compatible: nxp/nca9555, bus: i2c4 @ 0x20}
  wire0: {compatible: tasuki/line-loopback, a: mcu.PA8, b: mcu.PE11}
  oled: {compatible: solomon/ssd1306, bus: i2c1 @ 0x3c}
  sd0: {compatible: tasuki/sd-spi, bus: {from: spi1, cs: mcu.PD14, mode: 0, rate: 400 kHz}}
```

- A build selects a fixture with `--fixture <name>` (`target.fixture`,
  `-Dfixture=`). The fixture must be on the selected board.
- **Attached hardware lives in the fixture.** Every device wired to a bench
  that has a binding is described in the fixture's `io` file, never in an
  application. That file joins the description after the board's IO file
  and before the application's devices, and it may include another fixture's
  IO file (a pair fixture includes its board's bench).
- **Its devices imply their features,** as an app's devices do: building with
  `bench-h755` turns on `ssd1306` and `sd`
  ([applications](apps.md#features-from-devices)).
- **Facts** are what tests (`build_config.require_fixture`) and an app's
  composition key on. They are `has` plus one per described device, named by
  its compatible's model (`solomon/ssd1306` gives `ssd1306`, `tasuki/sd-spi`
  gives `sd-spi`); a device reached through a remote bus gives
  `remote-<model>` instead. `has` holds only facts no binding expresses: a
  card in a reader (`sd-card`), a cable (`ethernet`).
- **`peer`** names the other board of a two-board bench. The pair fixtures
  (`pair-h563`, `pair-h755`) each include their board's bench and add the
  remote bus to the peer, so no description tests which board it is built
  for.
- Which physical unit, probe serial and host paths a bench uses stay in
  untracked local HIL configuration (`local/hil/`).

### The fixtures

| Fixture | Devices |
| --- | --- |
| `bench-h563` | MCP3425 at 0x68 on I2C1 (and its `probe_V` signal); SD reader on SPI1 |
| `bench-h755` | NCA9555 on I2C4, PA8–PE11 loopback resistor, SSD1306 on I2C1, SD reader on SPI1 |
| `bench-h503`, `bench-h533` | SSD1306 on I2C1 |
| `pair-h563`, `pair-h755` | Their board's bench, plus the remote bus to the other board |

### Glossary

- **Feature:** software compiled into a build (`sd`, `net`, `ssd1306`),
  from `targets/features.yaml`. Selected by the app, its devices or the
  command line.
- **Binding:** what a device's `compatible` names: its driver, interfaces
  and properties ([IO descriptions](io.md)).
- **Implied feature:** a feature a binding needs (`implied_by`), turned on
  by a device being present.
- **Fixture:** a test bench: a board, the devices attached to it, and facts.
- **Fact:** something a fixture has that tests and compositions ask about:
  each described device's model, plus `has`.
- **Variant:** another description beside an app's `app.io.yaml`
  ([applications](apps.md#variants)).

## Features

`targets/features.yaml` (`schema: tasuki-features/1`) lists every feature,
in resolved order, and what each needs:

| Key | Meaning |
| --- | --- |
| `stm32: true` | Needs an STM32 build |
| `requires: {features: [...], peripherals: [...]}` | Named features, which resolution adds, and chip peripherals that must exist (STM32 only) |
| `stm32_requires: {features: [...]}` | Features added only on STM32 builds |
| `requires_any: [[a], [b, c]]` | At least one group, all of whose features are selected |
| `conflicts: [...]` | Features that cannot be selected with this one |
| `bootloader: true` | Needs `-Dbootloader=true` |
| `boards: [...]` | Only these boards. Use it only for what a description cannot state yet |
| `implied_by: [compatible, ...]` | Bindings whose devices turn this feature on ([applications](apps.md#features-from-devices)) |

A feature states requirements on the target, not lists of boards: `net`
requires the `ETH` peripheral, and `otp` requires `OTP`. A feature the
target cannot meet is refused with a reason, for example `Feature net needs
ETH; stm32h533re has none`.

### The features

| Feature | Provides | Needs |
| --- | --- | --- |
| `uart` | The ST-LINK UART as a console port (`vcp` stream; USART3 on the H563 and H755) | STM32 |
| `usb` | USB CDC as a console port (`usb` stream) and USB middleware | STM32 |
| `net` | lwIP service and library; Ethernet on STM32 | |
| `tcp` | TCP 1000 as a console port (`tcp1000` stream) | `net` |
| `health` | Watchdog, health checks and retained faults | STM32 |
| `machine-check` | [Incremental register, RAM and flash tests](services.md#machine-checks) | H503, H533 and H563 Nucleo |
| `sd` | SPI1 SD card session and `sd` diagnostic commands | STM32 |
| `sd-dma` | DMA for SD payloads | `sd` |
| `fatfs` | FatFs library; on STM32 the `fs` module on the SD card | `sd` on STM32 |
| `file-transfer` | Files and directories on TCP port 1002 | STM32, `net,fatfs` |
| `ssd1306` | 128×64 I2C display and shared bus diagnostics | STM32 |
| `remote-bus` | Serve I2C1 and LD3 over UDP and use the other board's ([remote bus](io.md#remote-bus)) | STM32, `net` |
| `stream-bridge` | TCP 2000 bridged to the USB port, which leaves the console ([byte streams](io.md#byte-streams)) | STM32, `net,usb` |
| `ota` | Firmware updates; over TCP with `net`, from an SD file with `fatfs` | `-Dbootloader=true`, and `net` or `fatfs` |
| `otp-emulator` | OTP commands on the bank-B flash emulator | H563, `-Dbootloader=true` |
| `otp` | OTP commands on the chip's own OTP (read-only unless `otp_programming`) | a chip with OTP: the H563, H533 and H503 |

## Resolution

A build request is a platform, a board (STM32), a fixture, a feature list and
the bootloader flag. Resolution:

1. The requested names are the whole list: nothing is added by default.
   Each must be a known feature (`default` is an error).
2. Each feature's required features (`requires`, and `stm32_requires` on
   STM32) are added, transitively, and recorded as "required by" the
   feature that needed them.
3. Features are put in the order of `targets/features.yaml`.
4. Every selected feature's rules are checked: `stm32`, `boards`, the board's
   `unsupported`, required peripherals, `requires_any`, `conflicts` and
   `bootloader`.
5. The bootloader flag needs a board with a bootloader policy. A fixture
   needs an STM32 build on its own board.

Every problem is reported together, and any problem fails the configure.
Each resolved feature carries its source: "required by tcp", or what the
request said (`target.features`, a device, `--features`, `-Dfeatures`).
Tasuki's own builds take the request from `-Dfeatures`; app builds from the
app ([applications](apps.md#feature-resolution)).

## Tools and generated outputs

- `tools/target.py check`: loads and cross-checks every description and
  every board's flash layout.
- `tools/target.py list`: each board's chip, vendor package, console ports,
  bootloader, fixtures, and each feature it refuses with the reason.
- `tools/target.py meson`: resolves a build and prints `key value` lines for
  Meson (platform, chip, CPU flags, float ABI, CMSIS define, programmer,
  features and their sources, fixture and its facts and IO file, and the board's directory, IO
  file, linker script, system source and resolved build parts). Configure
  fails with its diagnostics. `--app` resolves an
  [application](apps.md#feature-resolution) instead.
- `tools/target.py header`: writes `target.hpp`, the board's C++ facts:
  `target::kBoard`, `kChip`, `kLedCount`, `kLedsActiveHigh`,
  `kButtonActiveHigh`, and the `TARGET_LED_PORTS`, `TARGET_LED_PINS`,
  `TARGET_BUTTON_PORT` and `TARGET_BUTTON_PIN` macros. Include it after the
  device HAL header.
- The Meson `board` option is a free string checked by the tool. Empty means
  an application description's board, or `nucleo-h563zi` for Tasuki's own
  builds.
