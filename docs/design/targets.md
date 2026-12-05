# Target configuration: CPUs, families, chips and boards

**Status: design rationale.** The [targets specification](../spec/targets.md)
states the built behavior and wins where the two differ; this document keeps
the reasoning, the alternatives considered, the phased plan and its
measurements. Phases 1 to 6 are done; phase 7 (G0 hardware bring-up) has
begun: the NUCLEO-G0B1RE's UART console runs on hardware. The work
followed the NUCLEO-H503RB bring-up (commit `b3afc64`), which showed how much
board knowledge was scattered. G0B1 and H503 facts here were checked against
DS13560 Rev 6 (G0B1 datasheet), RM0444 Rev 6 (G0 reference manual), UM2324
Rev 5 (NUCLEO-G0B1RE), DS14053 Rev 4 (H503 datasheet), DS14539 Rev 3 (H533
datasheet) and UM3121 Rev 6 (NUCLEO-H503RB and NUCLEO-H533RE, board MB1814). Facts still marked
*(verify)* are not in those documents.

## Contents

- [Goals](#goals)
- [What a board touches today](#what-a-board-touches-today)
- [Layers](#layers)
- [Description files](#description-files)
- [Features as requirements](#features-as-requirements)
- [How the build and code consume a target](#how-the-build-and-code-consume-a-target)
- [Board builds](#board-builds)
- [The Cortex-M0+ family layer](#the-cortex-m0-family-layer)
- [Flash layouts](#flash-layouts)
- [Boot options for small parts](#boot-options-for-small-parts)
- [Test fixtures](#test-fixtures)
- [Worked targets](#worked-targets)
- [Phasing](#phasing)
- [Decisions](#decisions)
- [Proposal: bench hardware in fixtures](#proposal-bench-hardware-in-fixtures)
- [Open questions](#open-questions)

## Goals

1. **One place per fact.** A chip's memory, core, peripherals and pins are
   written once; a board's LEDs, button, console ports, clocks and probe are
   written once. The build, the C++ code, the IO checker, tools and tests
   read them from there.
2. **Adding a board is adding files**, not editing shared Meson, C++ or test
   tables. Adding a chip of a known family is the same. Only a new family
   (the G0) needs new platform code.
3. **Features say what they need** (a peripheral, an amount of RAM, a
   bootloader layout, a family capability), and the build rejects a feature a
   target cannot meet, with a reason. No hand-kept board lists.
4. **Checked at configure time**, with the same strict YAML and diagnostics
   as IO descriptions.
5. **No behavior change for the existing boards.** The first phase is a
   refactor that produces the same images.

Not goals: a vendor-neutral HAL, runtime board detection, generating clock
trees (CubeMX stays the tool for clock and pin-mux code), or non-STM32 chips.

## What a board touches today

Adding the H503 edited or added all of these:

| Area | Where | What varies |
| --- | --- | --- |
| Board list | `meson.options` `board` choices | the name |
| Family and CPU | `meson.build` | `board -> platform`, `-mcpu`, `-mfpu` |
| Feature support | `meson.build` `feature_rules` | per-feature board lists, default features, bootloader allowed |
| Device define | `platform/stm32/families/stm32h5/cmsis/meson.build`, `platform/stm32/families/stm32h5/device.h` | `STM32H503xx` and its header |
| Missing peripherals | `platform/stm32/bus/driver.h`, `gpio.hpp`, `stm32h5/reliability.cpp` | `#if defined(GPIOE / I2C3 / SPI4 / FLASH_SR_OBKERR)` |
| Board files | `platform/stm32/boards/<board>/` | startup, linker script (memory, minimum stack), clocks, MPU region, HAL modules, IRQ handlers, USB glue |
| Board constants | `board_config.h` | name, LED count, USB output size, I2C1 pins |
| IO | `platform/stm32/families/stm32h5/stm32h503.h`, `board.io.yaml`, `app.io.yaml` overlay | MCU pins and instances, buses, console ports |
| Example build | `examples/stm32_console/meson.build` | `io_chip` map, IWDG handler boards, M4 image |
| Tools | `tools/programming`, `tools/boot_layout.py`, starters, `tests/io_check/test_cli.py` `CHIPS` | flash family, layout, chip maps |
| Hygiene | `tools/check.py`, `.st_config.py` | vendor-file exclusions |
| Budgets | nowhere | RAM was found by building and reading `size` |

## Layers

Each layer refines the one above it, and each names only what it adds:

| Layer | Examples | Owns |
| --- | --- | --- |
| **Architecture** | `armv8m.main`, `armv7e-m`, `armv6-m` | Instruction-set capabilities the code depends on: lock-free atomics, `BASEPRI`, `MSPLIM`, CFSR fault status, DWT, unaligned access |
| **Family** | `stm32h5`, `stm32h7`, `stm32g0` | Vendor package (STM32CubeH5/H7/G0), HAL component names, platform adapter (`platform/stm32/families/stm32h5`...), peripheral IP versions (I2C v2, SPI v1/v2, GPDMA or DMA+DMAMUX), flash programming unit and page size, reliability adapter |
| **Chip** | `stm32h503rb`, `stm32h533re`, `stm32h563zi`, `stm32h755zi`, `stm32g0b1re` | Core and FPU, maximum clock, flash and RAM regions, CMSIS define and startup file, peripheral instances, pins (today's MCU binding) |
| **Board** | `nucleo-h503rb`, `nucleo-g0b1re` | Chip, board directory (CubeMX code), LEDs and button, console ports, clock source, debug probe and programmer, default features, the board's IO description, bootloader layout if any |
| **Fixture** | `bench-h563`, `bench-h755` | A board plus what is wired to it: attached devices and their buses, loopback wires, network and host connections. The HIL suites run against fixtures |
| **Application** | `examples/stm32_console` | Features selected, IO description, component table |

The H755 shows why the board, not the chip, owns cores: one board image set
has an M7 application and an M4 that only sleeps. A board lists its images;
each image names a core of the chip.

## Description files

Descriptions live in `targets/` and use the IO layer's strict YAML subset and
units. A chip description absorbs today's MCU binding, so the IO checker and
the build read the same pins and instances.

```yaml
# targets/chips/stm32g0b1re.yaml  (DS13560 Rev 6, RM0444 Rev 6)
schema: tasuki-chip/1
chip: stm32g0b1re
family: stm32g0
cores:
  main: {arch: armv6-m, cpu: cortex-m0plus, fpu: none, max_clock: 64 MHz}
cmsis: {define: STM32G0B1xx, startup: startup_stm32g0b1xx.s}
memory:
  # Always dual-bank at 512 KiB: banks at 0x08000000 and 0x08040000.
  flash: {base: 0x08000000, size: 512 KiB, banks: 2, page: 2 KiB, program_unit: 8 bytes}
  # 144 KiB without parity, or 128 KiB with the RAM_PARITY_CHECK option bit.
  ram:   {base: 0x20000000, size: 144 KiB}
peripherals: [I2C1, I2C2, I2C3, SPI1, SPI2, SPI3, USART1, USART2, USART3, USART4,
              USART5, USART6, LPUART1, LPUART2, USB_DRD_FS, UCPD1, UCPD2, FDCAN1,
              FDCAN2, IWDG, TIM2]       # TIM2 is 32-bit; DMA1 (7) + DMA2 (5) via DMAMUX
pins: [PA0-PA15, PB0-PB15, PC0-PC15, PD0-PD6, PD8-PD9, PF0-PF2]   # 60 I/Os, LQFP64 "GP"
```

```yaml
# platform/stm32/boards/nucleo-g0b1re/board.yaml (beside the board's code
# and its board.io.yaml)
schema: tasuki-board/1
board: nucleo-g0b1re
chip: stm32g0b1re
leds: [{name: LD4, pin: PA5, active: high}]  # UM2324 6.10
button: {pin: PC13, active: low}             # pin per UM2324 6.11; polarity: verify
console:
  vcp: {instance: USART2, tx: PA2, rx: PA3}  # UM2324 Table 8 (SB16/SB18 on)
clock: {hse: none, lse: 32.768 kHz}          # no HSE crystal; USB would use HSI48+CRS
usb: none                                    # no user USB connector on MB1360
probe: {interface: stlink-dap, target: stm32g0x}
features:
  default: [uart]
  unsupported: {net: no Ethernet MAC}
bootloader: none                             # a layout can be added later
```

The board's `io` description keeps buses, devices and signals; the board file
keeps what is not IO (images, probe, defaults). Per-board constants that C++
needs today in `board_config.h` (LED count, I2C1 pins, USB output size) come
from these files instead.

## Features as requirements

Each feature states requirements on the target rather than listing boards:

```yaml
# targets/features.yaml (as built; it replaced feature_rules in meson.build)
net:     {requires: {peripherals: [ETH]}}
tcp:     {requires: {features: [net]}}
health:  {stm32: true, requires: {peripherals: [IWDG]}}
fatfs:   {stm32_requires: {features: [sd]}}
ota:     {stm32: true, bootloader: true, requires_any: [[net], [fatfs]]}
otp-emulator: {stm32: true, boards: [nucleo-h563zi], bootloader: true, conflicts: [otp]}
```

The tool evaluates them and reports, for example, `Feature net needs ETH;
stm32h533re has none` (DS14539 has no Ethernet MAC). Bench hardware such as
the H563's MCP3425 is not a feature at all: it comes from the selected
[test fixture](#test-fixtures). Family capabilities (`spi_dma`,
`fault_capture`) are not built yet; boards list what they cannot support yet
with a reason instead.

**Budgets.** The linker already rejects too little stack. Phase 6 chose
link-time reports over estimates before linking: each build's
`memory-summary.md` gives every image's use of each memory region, and CI
publishes them. Summing declared buffers was rejected because few large
buffers are declared (lwIP's pools and the SD driver's are not); measured
per-feature costs are additive (within about 1 KiB on the H563) and remain
the option for small parts.

## How the build and code consume a target

**Meson.** At configure time, `meson.build` runs `tools/target.py meson
--board <name> --features <list>`, which checks the descriptions and prints
`key=value` lines that Meson turns into variables: `family`, `cpu_flags`,
`cmsis_define`, `startup`, `board_dir`, `linker`, resolved `features`,
`hal_components`, `probe_family`, `io_chip`. Configure fails with the tool's
diagnostic. `meson.options` `board` becomes a free string checked by the tool
(Meson combos would otherwise need editing per board).

Alternative considered: generate a machine file before `meson setup` and read
it with `meson.get_external_property()`. It keeps Meson declarative but adds a
setup step and breaks `meson configure -Dboard=...`. The `run_command` route
keeps today's workflow.

**C++.** The tool also writes `target.hpp` at build time (beside `io.hpp`):
`target::kName`, `kLedCount`, LED and button pins, the I2C1 pins and the
USB output size, replacing those `board_config.h` constants. Peripheral
presence stays on CMSIS (`#if defined(I2C3)`), which is already correct and
needs no generated flags. Architecture capabilities become
`TASUKI_ARCH_HAS_*` macros from the family layer (see below).

**Tools and tests.** Programming, boot layout, starters and the checker tests
read the chip and board files instead of their own `h563`/`h755` maps.

## Board builds

A board's code is built from its description, not from a `meson.build` of
its own. The `build:` section of `board.yaml` lists, relative to the board
directory:

```yaml
build:
  hal: [cortex, icache, rcc, rcc_ex, flash, flash_ex, gpio, dma, dma_ex, pwr, pwr_ex, exti,
        uart, uart_ex]                 # the family's HAL components main.c needs
  sources: [Core/Src/main.c, Core/Src/stm32h5xx_it.c, Core/Src/stm32h5xx_hal_msp.c,
            Core/Src/syscalls.c, startup_stm32h563xx.s, console.cpp]
  includes: [., Core/Inc]
  linker_script: STM32H563xx_FLASH.ld
  system_source: Core/Src/system_stm32h5xx.c   # CubeMX's, vector-table patched
  features:                            # parts added when a feature is selected
    usb: {hal: [pcd, pcd_ex, ll_usb], sources: [usb/usb_device.c], includes: [usb]}
    net: {hal: [eth, eth_ex], sources: [ethernet/ethernet_board.cpp], includes: [ethernet],
          defines: [ETH_RX_DESC_CNT=8]}
```

`tools/target.py` checks that every file exists and every feature is known,
and resolves the section for the selected features into `board_*` lines:
the base part, then each selected feature's part. `platform/stm32/boards/meson.build`
is the one recipe for every board. It adds what every board of a family gets:
the family's platform library, HAL driver and fault handlers
(`<family>_board_sources`), the console, and the Tasuki dependency of each
selected feature (the USB console, the Ethernet driver). Defines apply to the
whole firmware, as a dependency's compile arguments do.

What a description cannot say goes in an optional `meson.build` in the board
directory, which the recipe runs after resolving the description and which
may add to `board_sources`, `firmware_deps` and `firmware_images`. Only the
NUCLEO-H755ZI-Q has one: it builds the sleeping Cortex-M4 image and patches
CubeMX's `hal_conf.h` (Ethernet descriptor count).

This is also the contract an application's own board would meet; that
boards outside the repository are not supported yet is a TODO.md item (Meson's
sandbox keeps Tasuki from compiling an app's files, so the board's sources
would be handed over as a dependency, as an app's are).

## The Cortex-M0+ family layer

The G0B1 is the first ARMv6-M target. These are the assumptions in today's
code that it breaks, found by searching the tree:

| Assumption | Where | ARMv6-M | Plan |
| --- | --- | --- | --- |
| Lock-free read-modify-write atomics | `fetch_add`, `exchange`, `compare_exchange` in `lib/hal/detail/counters.hpp`, `lib/hal/transaction.hpp`, `lib/io/stream.hpp`, `lib/io/remote/client.hpp`, `platform/stm32/console/{uart,usb}.cpp` | No LDREX/STREX; GCC emits `__atomic_*` calls | A small `core::atomic` helper that uses the platform's PRIMASK critical section on ARMv6-M and `std::atomic` elsewhere; a `static_assert` that every `std::atomic` used in interrupt paths is lock-free on the target |
| Stack limit register | `msr MSPLIM` in the startup files; `SCB_CFSR_STKOF` in `stm32h5/reliability.cpp` | No MSPLIM, no STKOF | A no-access MPU region below the stack as the guard (the G0B1 has an MPU; its region count is in the Cortex-M0+ programming manual, *verify*); stack painting stays |
| Configurable fault status | `CFSR/HFSR/BFAR` in `stm32h5/reliability.cpp`, printed by `lib/watchdog/health.hpp` | HardFault only, no status registers | Family-specific fault record fields; the health report prints what the family captured |
| Critical sections | `platform/stm32/detail/tim2*.hpp` (PRIMASK) | Supported | No change |
| FPU | `-mfpu=fpv5-*`, hard-float ABI | None | `-mfloat-abi=soft`; check that log formatting stays integer-only on hot paths |
| Unaligned access | wire encoders and packed records | Faults | Audit `lib/util/wire.h` and protocol code for `memcpy`-only access |
| Flash programming unit | `boot::Flash` `write_size = 16` default, journal records | 8-byte double-words, 2 KiB pages (RM0444 3.3) | Already a parameter; a G0 layout sets 8 |
| RAM parity | none | Optional (option bit): a parity error raises NMI or a HardFault | Leave parity off (144 KiB) at first; the NMI hook exists already |

**Done in phase 5** (build only): the console builds for the G0B1RE with
the `uart` feature. Read-modify-write atomics are GCC's `__atomic_*` library
calls, supplied by `platform/stm32/families/stm32g0/atomic.c` with PRIMASK critical
sections, instead of a `core::atomic` wrapper: no shared code changed, and a
64-bit atomic would fail to link rather than tear. Plain atomic loads and
stores stay inline. The float ABI is soft (from the chip's `fpu: none`); the
stack paint loop avoids a post-indexed store; TIM2 and the UART console are
shared with the H5/H7 (the console's USART handle and interrupt now come from
`board_config.h`). Still open, and needed before health, fault capture or a
bootloader on the G0: the stack guard (an MPU region), the HardFault-only
fault record, and the unaligned-access audit. The shared SPI/I2C bus driver
is not compiled for the G0.

Peripheral IP that should be shareable after a register-name check: I2C (the
TIMINGR-based IP, RM0444 32.9.5), the USB full-speed device (crystal-less with
HSI48 and CRS, as on H5), IWDG. Different on the G0: SPI (CR1/CR2/SR/DR with
the data size in CR2, no transfer-size register), DMA (DMA1 and DMA2 through
DMAMUX rather than GPDMA), RCC and PWR (STM32CubeG0 HAL). TIM2 is 32-bit, so
the scheduler's TIM2 adapter should carry over. The NUCLEO-G0B1RE has no user
USB connector (its only USB is the ST-LINK's), so a USB console there needs
wiring to PA11/PA12 on the morpho header; the UART console comes first.

Without hardware the G0 is validated by: a G0B1 build in CI; the host and fake
suites; ARM compile checks of shared drivers for `armv6-m`; and link maps
against the memory regions. Hardware qualification is listed as outstanding
until a board is attached. (One was attached on 2026-12-05: see phase 7.)

## Flash layouts

Before phase 1, the board name also stood for the chip, and
`tools/boot_layout.py` keyed every layout value on it. Those values come from
three places, and now each lives there:

| Input | Belongs to | Where |
| --- | --- | --- |
| Flash base, bank size, sector size, programming unit (16 bytes H5, 32 bytes H7, 8 bytes G0), banks, operation timeout (5 s for the H7's 128 KiB sectors) | Chip | `memory.flash` in `targets/chips/` |
| Scheme: the bootloader area rounds up to whole sectors; each bank holds a metadata sector, then one slot; bank B's leading area holds the OTP emulator or a second core's image | A rule on the geometry | `boot_layout()` in `tools/tasuki_io/targets.py` |
| Bootloader reservation (32 KiB), product ID, OTP-emulator size, second-core image | Board policy (the product ID is a product property; it stays with the board until applications describe products) | `bootloader:` in the board's `board.yaml` |

`tools/boot_layout.py --board <name>` applies the rule and writes the same
`layout.json`, `layout.h` and linker scripts as before (byte-identical for the
H563 and H755). `tools/target.py check` applies it to every board with a
policy and reports a layout that cannot work.

All five worked chips are dual-bank: the H563 and H755 (1 MiB banks), the
G0B1 (two 256 KiB banks, always dual at 512 KiB), the H533 (512 KiB in two
banks) and the H503 (two 64 KiB banks). On the H503 a 32 KiB bootloader area
and a metadata sector leave a 24 KiB slot, far below today's 94 KiB console
image, so A/B there needs a much smaller application, a smaller bootloader or
a different split; it has no policy yet. A single-bank split is not built: the
rule rejects chips without two banks.

A custom board on the same chip gets the same layout by reusing the policy.

## Boot options for small parts

The A/B scheme keeps a fallback image and lets the running application
download its successor into the other slot, but it needs two slots plus the
bootloader and metadata. Parts like the H503 (128 KiB) cannot hold two copies
of today's console, and the G0 range goes smaller still. This phase decides
what such parts get instead. Measured on the current builds:

- **The bootloader is 14.2 KiB** on the H563 (14,032 bytes of text) and
  15.7 KiB on the H755, of which about 2.5 KiB is printf-style logging
  (`_svfprintf_r`, `_printf_i`, a 64-bit divide). The journal, fault capture
  and image checks make up most of the rest.
- **The 32 KiB reservation is headroom, not rounding.** H5 sectors are 8 KiB,
  so the code needs a 16 KiB area there; only the H755's 128 KiB sectors force
  a large area. On the H503 a 16 KiB area would leave 40 KiB slots (64 − 16 −
  8) instead of 24 KiB, still well under the 94 KiB console. Changing the
  H563's reservation would move its slots, which existing factory images and
  packages assume, so it stays at 32 KiB; new boards choose their own.
- **The G0B1 does not need this phase for flash.** Its two 256 KiB banks and
  2 KiB pages give A/B slots of about 238 KiB with a 16 KiB area. Its limits
  are RAM and the core (see [the Cortex-M0+ family layer](#the-cortex-m0-family-layer));
  the smaller G0 parts (16-128 KiB) are the ones this phase is for.

Options, from least to most capable:

| Option | Bootloader | In-application update | Fallback |
| --- | --- | --- | --- |
| **No bootloader** (the H503 today) | None; the image starts at the flash base | None: SWD, or ST's ROM system bootloader (USART, and USB DFU where the part supports it, *verify* per part) | None |
| **Single slot with a resident updater** | Small: check the image CRC and jump; if the image is invalid or the application asked (a RAM or backup-register flag), receive a new image over the UART (or USB) and write it | The application reboots into the updater, which receives the image; the application never writes its own flash | No old image, but the updater stays, so a failed update can always be retried |
| **Single slot with staging** | Copies a verified staged image into the slot | The application downloads to a staging area: the other bank on chip (which costs the same flash as A/B), or external SPI flash or an SD card | Only with a backup copy |
| **Hardware bank swap** | None, or a tiny one: images are linked for one address, and the option bytes choose which bank appears there (H5 `SWAP_BANK`, G0 `nSWAP_BANK`; *verify* semantics per part) | The application writes the inactive bank, then requests a swap | The previous bank, after another swap |
| **A/B with a smaller bootloader area** | Today's bootloader, with the reservation sized to the code and sectors | As today | As today |

Notes for the decision:

- A bootloader with no choice to make (single slot, or no fallback) can drop
  the journal and its rollover, and most of the trial-boot logic. Without the
  printf path it might fit in 4-8 KiB; with a UART receiver, in one or two
  8 KiB H5 sectors. That needs measuring, not assuming.
- Without A/B, the `ota` feature's TCP and SD-file upload paths cannot write
  the running image. A board's policy would then declare which update path it
  has, and features that need in-application updates would require it.
- Bank swap needs each image to fit one bank: 64 KiB on the H503, so not the
  current console, but plausible for a small application.

**Decided in phase 4:** the H503 has no bootloader and no field update
(`bootloader: false`, so `ota` is refused); it is programmed over SWD. The
resident updater stays a design, to build when a part needs field updates
but cannot hold two images (likely a G0 board). New A/B boards size their
reservation from the measured bootloader rather than taking 32 KiB. Making
`ota` need an update path is already in place: it requires
`-Dbootloader=true`, which a board without a bootloader policy refuses.

**Measured in phase 4** (GCC 15.2, `-Os`, H5):

- Today's H563 bootloader: 14,044 bytes of text. By function: printf-style
  logging about 3.8 KiB, the A/B journal and boot control about 3.1 KiB,
  fault capture 1.4 KiB, the flash driver about 1 KiB, startup and vectors
  1.1 KiB. (It did not build with `-Dlogging=false` until after phase 4;
  CI now builds that combination.)
- A single-slot loader with no choice to make (check a `{magic, size, crc}`
  header in a metadata sector, verify the image CRC in software, jump): 1,276
  bytes, of which the vector table is 596. A prototype, built outside the
  tree.
- A resident updater adds the flash driver (about 1 KiB) and a polled UART
  with a small framing protocol (estimated 1-2 KiB): about 3-5 KiB in all,
  which still fits one 8 KiB H5 sector (or a few 2 KiB G0 pages). To confirm
  by building it.

For the H503 (two 64 KiB banks, 8 KiB sectors):

| Scheme | Bootloader | Metadata | Image space | Holds the 94 KiB console |
| --- | --- | --- | --- | --- |
| A/B, today's 32 KiB area | 32 KiB | 8 KiB per bank | 2 x 24 KiB | no |
| A/B, 16 KiB area (today's code) | 16 KiB | 8 KiB per bank | 2 x 40 KiB | no |
| A/B, minimal 8 KiB bootloader | 8 KiB | 8 KiB per bank | 2 x 48 KiB | no |
| Bank swap | none | none | 64 KiB | no |
| Single slot with a resident updater | 8 KiB | 8 KiB | 112 KiB | yes |
| No bootloader (today) | none | none | 128 KiB | yes |

So on the H503 only the resident updater gives field updates to an image of
this size; A/B is out however small the bootloader. It needs the board's
UART (USART3, the ST-LINK virtual COM port, not yet brought up) and a host
tool that talks to it; the update package's framing and CRC
(`lib/update/protocol`) are candidates to reuse.

## Test fixtures

A HIL configuration builds on a board and adds what is actually connected to
it. Before fixtures, that knowledge was split three ways: Meson features that
really meant "this bench has it" (`i2c-adc`, `nca9555`, `gpio-loopback`, with
`boards:` lists), devices in the example's `app.io.yaml` (`adc0` at 0x68,
`exp0` on I2C4, `wire0`), and local HIL TOML files (board, build directory,
probe serial, serial device paths).

A fixture description, committed under `targets/fixtures/`, names its board,
an optional IO file with the attached hardware, and the facts tests and
components key on:

```yaml
# targets/fixtures/bench-h755.yaml
schema: tasuki-fixture/1
fixture: bench-h755
board: nucleo-h755zi-q
io: bench-h755.io.yaml        # an IO description: exp0 on I2C4, wire0 on PA8/PE11
has: [ssd1306, nca9555, line-loopback, sd-card, ethernet]
```

- **Builds** select a fixture (`-Dfixture=bench-h755`) or only a board. The
  fixture must be on the selected board. Its IO file joins the description as
  an extra include, after the board file and before the application's
  devices; the example selects the modules for the facts that have one
  (`nca9555`: the `exp` module, `line-loopback`: `wire`). The `i2c-adc`,
  `nca9555` and `gpio-loopback` features are gone.
- **HIL tests** require fixture facts (`build_config.require_fixture(build,
  'nca9555')`, from `build-config.json`) and skip naming the missing fact.
- **Not built yet**: wiring details (which expander lines are joined, through
  what), peers for the two-board pair, and moving the SD card, display and
  Ethernet tests from build features to fixture facts.
- **What stays local**: which physical unit and which host paths. A small
  untracked file per bench maps the fixture to its probe serial, serial
  devices, debugger ports and build directory; today the HIL TOML files hold
  that, plus the board.

The H503 bench (`bench-h503`: an SSD1306 on I2C1 PB6/PB7) has no IO file: the
display is the example's generic `oled` node, selected by the `ssd1306`
feature, on the I2C1 pins the board file gives.

## Worked targets

| Target | Exercises |
| --- | --- |
| NUCLEO-H563ZI | The reference: every feature, bootloader, OTP |
| NUCLEO-H755ZI-Q | Second family, two cores and images, different flash geometry |
| NUCLEO-H503RB | Small chip of a known family: missing peripherals, 32 KiB RAM, feature limits |
| NUCLEO-H533RE | A new chip of a known family added by files alone, then tested on the attached board: the acceptance test for phases 1 and 2. STM32H533RE: 250 MHz Cortex-M33 with FPU, 512 KiB flash in two banks, 272 KiB contiguous SRAM (128 + 80 + 64 KiB from 0x20000000), USB FS and UCPD, no Ethernet; its LQFP64 pinout is the H503RB's (49 I/Os, no PB9 or PB11). The NUCLEO-H533RE is the same MB1814 board as the NUCLEO-H503RB (UM3121): LD2 on PA5 (high lights it), B1 on PC13 (high when pressed), Arduino D15/D14 on I2C1 PB6/PB7, 24 MHz HSE crystal, user USB-C; its default ST-LINK virtual COM port is USART2 on PA2/PA3, where the H503's is USART3 on PA4 TX / PA3 RX |
| NUCLEO-G0B1RE | A new family and architecture: the family layer and ARMv6-M capabilities; UART console on hardware |

## Phasing

1. **Descriptions for the existing boards.** Chip, board and fixture files for
   the H563, H755 and H503 benches; `tools/target.py` with checks and tests; Meson reads
   it; feature rules become requirements; `target.hpp` replaces the board
   constants. Acceptance: identical `io.hpp` and the same image sizes for
   every current configuration, and all host, ARM and H563 HIL checks pass.
   Done in steps, each with that check:
   1. Family, chip and board files, `targets/features.yaml` and the tool;
      Meson takes family, CPU flags, CMSIS define and resolved features from
      it (done).
   2. Chip files become the MCU bindings the IO checker reads (done).
   3. `target.hpp` replaces the `board_config.h` constants (done for the
      board's own facts: names, LED count, LED and button pins; the I2C1 pins
      and USB output size are IO facts, already in each `board.io.yaml`, and
      move to generated IO code later).
   4. Fixture files and `-Dfixture`; HIL tests require fixture facts (done
      for the bench hardware: the MCP3425, NCA9555 and loopback wire; the
      SD card, display and Ethernet are listed as facts but their tests still
      key on build features).
   5. Boot layouts from the chip's flash geometry (done).
2. **H533 by files alone.** Add the chip and board descriptions and the
   board directory; no shared Meson, C++ or test-table edits. Anything that
   still needs one is a phase 1 gap. Bring it up on the attached board (USB
   console and the UART console at least) and give it a HIL configuration.
   Done for the USB console and the SSD1306 (the UART console waits for UART
   board code, as on the H503). The H533 needed these shared edits, each now
   fixed so the next board does not:
   1. `platform/stm32/families/stm32h5/device.h` mapped chip defines to CMSIS headers; the
      build now passes the header named by the chip's define.
   2. The console's ports named the H563's UART node (`usart3`) and the
      board-level `tcp1000`; every board now names its ST-LINK UART `vcp`,
      `tcp1000` moved to the application, and the H503's console overlay
      went.
   3. `tests/arm/bus.cpp` chose its bus header from a list of chip defines;
      it now uses the family.
   4. The bus driver guarded SPI4-SPI6 together; the H533 has SPI4 only.
   5. Format and search exclusions listed each board's generated directories;
      they now match any board directory.
   6. Target and binding tests listed every board, chip and fixture; they now
      check that every description file loads.
3. **CubeMX projects for the small boards.** The H503 and H533 board
   directories were adapted by hand from the H563's CubeMX output and ST's
   templates, so they have no `.ioc` and CubeMX cannot regenerate them.
   Create `.ioc` projects for both, regenerate `Core/`, and keep Tasuki's
   additions (the startup stack paint, the read-only-area MPU region, the
   fault and NMI hooks) where regeneration preserves them. Settle the open
   question of where CubeMX output lives at the same time.
   Done: the board's `cubemx.txt` (first `tools/cubemx/<board>.txt`) is a
   headless STM32CubeMX script that builds the board's configuration (LED
   and button pins, ICACHE, the MPU preset for the read-only area, HSI to
   PLL1 at 250 MHz, USB on HSI48);
   `tools/cubemx.py configure` replays it into `<board>.ioc`, and
   `tools/cubemx.py generate` regenerates `Core/` in a scratch copy, so
   CubeMX keeps the USER CODE blocks and never touches the board's startup
   file, linker script or CMake files. Tasuki's `main.c` and interrupt hooks
   live in USER CODE blocks, taken once from the H563 with
   `--user-code-from`; the MPU region is now CubeMX's own. Regenerating an
   unchanged `.ioc` changes nothing. `system_stm32h5xx.c` stays as CubeMX
   writes it on every H5 board (the H563's hand edit is gone): the build
   swaps its vector-table line for a call to `tasuki_set_vector_table()`,
   built without PIC because it runs before `.data` (and so the GOT) is
   initialized, and linked from a library so slot A and slot B keep one
   layout. The H563 and H755 later moved to scripts too
   (each board's `cubemx.txt`); `cubemx.py`
   regenerates each core's `Core/` on the dual-core H755, whose shared
   `Common/` system file stays Tasuki-maintained.
4. **Boot options for small parts.** Done: measured today's bootloader and a
   minimal single-slot loader, and decided the H503 has no bootloader. The
   resident updater is deferred until a part needs it. See
   [boot options for small parts](#boot-options-for-small-parts).
5. **G0 family, build only.** Done: the STM32CubeG0 submodule,
   `platform/stm32/families/stm32g0`, the G0B1RE descriptions and CubeMX-generated board
   directory (with its `cubemx.txt`), and the USART2 console,
   built in CI. Not done: USB (the board has no connector), I2C, health and
   the remaining ARMv6-M items above. Nothing has run on G0 hardware.
6. **Budgets.** Done as reports, not estimates: each image's memory report
   gives per-region use from its linker map, `memory-summary.md` tabulates a
   build, and CI publishes each ARM build's table and reports. The linker's
   regions and stack-minimum assertion remain the check. Configure-time
   estimates (measured costs per feature and board) were measured to be
   additive on the H563 but deferred until a small G0 part needs them; see
   [docs/guides/memory.md](../guides/memory.md#build-reports).
7. **G0 hardware bring-up.** Started 2026-12-05 with a NUCLEO-G0B1RE: the
   UART console and logs run and pass `tests/hil/nucleo-g0b1re`. The only fix
   needed was in the shared TIM2 adapter, whose forced update could leave UIF
   set on the G0 after its SR clear and storm the update interrupt before the
   platform was ready; it now sets URS first. The TIM2 carry-over predicted
   above otherwise held. Health, I2C and USB remain (TODO.md).

## Decisions

1. **Names follow ST's Nucleo convention**: boards are `nucleo-h563zi`,
   `nucleo-h755zi-q`, `nucleo-h503rb`, `nucleo-h533re`, `nucleo-g0b1re`; chips
   are `stm32h563zi` and so on. The short `h563`-style names are gone
   (renamed in the commit after this design).
2. **The G0 console starts on its UART** (the ST-LINK virtual COM port); USB
   follows.
3. **Chip and board are separate layers**, and boot layouts derive from the
   chip's flash geometry with policy from the board or application (see
   [flash layouts](#flash-layouts)).
4. **HIL configurations build on boards** and add what is actually connected
   to them, as committed fixture descriptions plus a local file for serials
   and paths (see [test fixtures](#test-fixtures)).
5. **One tool package.** Targets live in the IO checker's package
   (`tools/tasuki_io/targets.py`, entry point `tools/target.py`), and chip
   files double as the MCU bindings, so the build and the IO checker share
   one model of each chip.
6. **A board is one directory** (decided after the apps work):
   `platform/stm32/boards/<board>/` holds the board's description
   (`board.yaml`, whose location gives its code directory and IO file), its
   `board.io.yaml`, its CubeMX script (`cubemx.txt`) and its code. Families,
   chips and fixtures stay in `targets/`: a chip has no code of its own (the
   startup file and linker scripts track the board's CubeMX project), and a
   fixture is wiring, not code.

## Proposal: bench hardware in fixtures

**Status: built.** The [targets specification](../spec/targets.md#fixtures)
describes the result, with the glossary.

### The problem

Three related ideas use three vocabularies, and bench hardware is split
between them:

- A **feature** is software compiled into a build (`sd`, `ssd1306`, `net`).
- A **fixture fact** says a bench has some hardware (`sd-card`, `ssd1306`,
  `ethernet`).
- A **binding** describes a device; its compatible can **imply** a feature.

Where each bench device is described today:

| Hardware | Described in | Selected by |
| --- | --- | --- |
| H563 MCP3425 (`adc0`) | `bench-h563.io.yaml` | the fixture |
| H755 NCA9555 and its PG8 supply, loopback wire | `bench-h755.io.yaml` | the fixture |
| SSD1306 (`oled`) on the H755, H503 and H533 benches | the console example's `app.io.yaml` | `when: features has ssd1306` |
| SD card (`sd0`, the benches' PD14 chip select) | the console example's `app.io.yaml` | `when: features has sd` |
| The two-board pair's remote devices | the console example's `app.io.yaml` | `board == nucleo-h563zi` and the `remote-bus` feature |

So the same kind of thing, an attached device, is described in a fixture or
in the app depending on when it was added. A bench's SD card wiring lives in
an application. A test that needs the display checks the `ssd1306` feature,
the `ssd1306` fact, or both. The SD card, display and Ethernet still appear
as both features and facts (this design's phase 1 left them so).

### Proposal

1. **Attached hardware lives in the fixture.** Every device wired to a bench
   that has a binding goes in the fixture's IO file: the SSD1306 in
   `bench-h503.io.yaml`, `bench-h533.io.yaml` and `bench-h755.io.yaml`, and
   the SD card (with its chip select) in `bench-h563.io.yaml` and
   `bench-h755.io.yaml`. The console example stops describing bench devices.
2. **Features follow from those devices.** Building with a fixture implies
   the features its devices need (`solomon/ssd1306` implies `ssd1306`), as
   app devices already do. That needs derivation to be on, which is step 3
   of [simpler feature selection](apps.md#proposal-simpler-feature-selection).
3. **Facts only for what has no binding.** A fixture's `has:` keeps facts a
   binding cannot express: a cable (`ethernet`), a card inserted in the
   reader (`sd-card`), a peer board. Facts that name a described device go
   away; tests ask the build whether the device is present instead.
4. **Tests check one thing each.** A test that needs hardware requires the
   fact or the device; a test that needs software requires the feature. A
   skip names which one was missing.
5. **The pair as a fixture.** The two-board bench becomes fixtures with a
   peer (`pair-h563` and `pair-h755`, each naming the other board), and the
   remote devices move into their IO files, so no description tests
   `board ==`.
6. **One glossary.** The targets specification defines feature, fixture,
   fact, binding and implied feature in one place, and the guides use those
   words only.

### Steps

1. Glossary in the targets spec; tests checking facts for hardware and
   features for software.
2. Move the SSD1306 and SD card into the fixtures' IO files, together with
   making derivation always on, since that is when fixture devices can
   imply their features. Remove facts that name described devices.
3. The pair as fixtures with a peer, and the remote devices out of the
   console example.

### Decisions and open questions

1. **Tests keep fact names.** A fixture's facts include ones computed from
   its described devices (a `solomon/ssd1306` device gives `ssd1306`), so the
   HIL suites keep asking for `ssd1306` and `nca9555`; `has:` lists only
   facts no binding expresses.
2. **The pair is in scope** for the same change.
3. **A bench without its hardware attached** (open). With devices in the fixture, a
   bench whose display is unplugged still builds the display. That matches
   how a fixture names the intended wiring; building without it means
   building without the fixture.

## Proposal: boards in an app's project

**Status: built.** [An app's own board](../spec/apps.md#an-apps-own-board)
describes the result. Beyond the proposal, building it found:

- **A board's own parts imply features.** A product board's display or card
  reader is described in its `board.io.yaml`, not in each app, so derivation
  now counts the board's devices that are not `optional`. Tasuki's boards
  have only optional buses and `when:` ports, so their builds are unchanged.
- **The family code named the H563's memory.** The flash driver's bank
  boundary (0x08100000), the flash end, the RAM end and the factory-image
  checks were H563 numbers, wrong on any smaller H5. The chip's map is now
  defined for the build (`TASUKI_FLASH_*`, `TASUKI_RAM_*`) and written into
  `layout.json`.
- **The startup file is its own key** (`build.startup`), so the bootloader
  can take it from either kind of board.

### The problem

A product's board is the product's, not Tasuki's. Today every board is a
directory under `platform/stm32/boards/`, so building for a board Tasuki
does not ship means changing Tasuki. Two things stand in the way:

- **Discovery.** `targets.load()` and every tool that takes `--board`
  (`tools/target.py`, `tools/app.py`, `tools/boot_layout.py`, the IO
  checker's board input, `tools/cubemx.py`) find boards only under
  `platform/*/boards/`.
- **Meson's sandbox.** Tasuki is a subproject of the app, and a subproject
  cannot compile the app's files or use them as build inputs. Checked: a
  subproject may `fs.read()` an app file and pass its absolute path in
  `link_args`/`link_depends`, but `files()` and a `custom_target` input
  outside it fail with `Sandbox violation`. The board's code therefore has to
  arrive as a dependency the app declares, as the app's own sources do.

The A/B bootloader adds a third: each bootloader is a board directory of its
own (`apps/bootloader/nucleo-h563zi/`), whose `main.cpp` hard-codes the
H563's device header and its log UART (USART3 on PD8, AF7), and which
compiles the board's startup file and patched system file itself.

### Proposal

**Naming.** `target.board` (and `--board`) takes either a Tasuki board name
or a path to a board directory, relative to the description:
`board: boards/acme-h533`. Tasuki board names never contain `/`, so the two
cannot be confused. The directory's `board.yaml` `board:` name must match the
directory name and must not be a Tasuki board's name.

**The contract is the existing one.** An app's board directory holds what a
Tasuki board's does: `board.yaml` (chip, LEDs, button, console, bootloader
policy, `build:`), `board.io.yaml`, the CubeMX code, linker script and
startup file, and optionally `cubemx.txt`. The chip must be one Tasuki
describes (`targets/chips/`); new chips are a later step.

**Discovery.** `targets.load()` takes extra board directories. `tools/app.py`
and `tools/target.py` resolve a path board, check it like any other, and pass
the absolute directory on (a new `board_directory` option, set by
`tools/app.py` with the board name); every tool that takes `--board` accepts
a directory.

**Building.** `tools/app.py` writes the board's resolved build into
`tasuki-target.ini`, with paths relative to the app's directory:
`tasuki_board_directory`, `tasuki_board_firmware_sources` (the `build:`
sources for the selected features), `tasuki_board_boot_sources` (the startup
and system files) and `tasuki_board_includes`. The app's `meson.build` gains
one block, before `subproject('tasuki')`:

```meson
# An app's own board (docs/spec/apps.md): its code travels as dependencies.
if meson.get_external_property('tasuki_board_directory', '') != ''
  foreach part : ['firmware', 'boot']
    meson.override_dependency('tasuki-board-' + part, declare_dependency(
      sources: files(meson.get_external_property('tasuki_board_' + part + '_sources')),
      include_directories: include_directories(
        meson.get_external_property('tasuki_board_includes'))))
  endforeach
endif
```

The block does nothing for a Tasuki board, so it goes in every example and
in blinky's copy-me layout. Tasuki then takes the board's code from
`dependency('tasuki-board-firmware')` instead of `files()`, and reads the
linker script and system file by path. What differs for an app's board:

- **The system file is not patched.** The patch is a `custom_target` on the
  board's file, which the sandbox forbids. An app's board ships its
  `system_stm32h5xx.c` with the vector-table line already replaced by
  `tasuki_set_vector_table()`; Tasuki reads it and fails the configure,
  naming the line to change, if it still sets VTOR itself. It compiles as an
  ordinary board source, so slot A and slot B keep identical layouts (the
  reason Tasuki's patched copy is a library).
- **No board `meson.build`.** What a description cannot say about an app's
  board is the app's own Meson code. Dual-core boards (the H755's M4 image)
  are therefore not supported as app boards yet.

**The bootloader becomes a family program.** `apps/bootloader/stm32h5/`
replaces `apps/bootloader/nucleo-h563zi/` and serves every H5 board with a
bootloader policy, Tasuki's or an app's:

- Its log UART (instance, TX pin and alternate function) comes from the
  board's `vcp` console, through a header `tools/target.py` generates, and
  its device header from the chip's CMSIS define. A board without a `vcp`
  console builds a bootloader that does not log.
- Its startup and system files come from the board: `files()` for a Tasuki
  board, `dependency('tasuki-board-boot')` for an app's.
- The H755's bootloader stays board-specific (dual core).

**The demo: `tasuki-app`.** A public repository, `djacobow/tasuki-app`, laid
out as a user's product would be: Tasuki pinned by a wrap, an app, and its
own board `boards/acme-h533`, a made-up product on the STM32H533RE with an
A/B layout, its LED, and the SSD1306 as an on-board part in its
`board.io.yaml`. Its CI builds the factory image and runs `flash-plan`. It is
the first project to use Tasuki from outside the repository, so it also
tests the "start your own project" path (the wrap, and initializing only
the vendor submodules a board needs).

**Inside Tasuki, a test keeps it working.** The demo pins a Tasuki commit, so
it cannot catch a regression. `tests/apps` gains a case that copies
`platform/stm32/boards/nucleo-h533re` into a temporary app as its own board
(renamed, with the patched system file), builds it with and without the
bootloader, and checks `flash-plan`; CI runs it.

### Steps

1. **Boards by path.** The loader, `tools/target.py`, `tools/app.py`,
   `tools/boot_layout.py`, the IO checker and `tools/cubemx.py` accept a
   board directory; the name and collision checks; unit tests.
2. **Board code as dependencies.** The properties, the app block in every
   example, `platform/stm32/boards/meson.build` taking
   `tasuki-board-firmware`, the system-file check, and the in-Tasuki app-board
   test (without the bootloader).
3. **The H5 family bootloader.** Generate the boot UART header, move the
   H563's bootloader to `apps/bootloader/stm32h5/`, take startup and system
   files from either source, and give the test case the bootloader. The H563
   HIL suite (A/B, OTA, watchdog) is the regression check.
4. **The demo repository.** Create `djacobow/tasuki-app` with the
   `acme-h533` board, pin it to the Tasuki commit from step 3, add its CI,
   and check it on the NUCLEO-H533RE: the factory image boots slot A through
   the bootloader, the console and display work, and slot B boots when
   selected.
5. **Docs.** The applications and targets specifications, a guide
   ("Your own board"), blinky's start-your-own-project section, and the
   TODO item.

### Decisions and open questions

1. **Validating A/B on the H533.** Updates need `net` (TCP) or `fatfs` (an SD
   file), and the H533 has neither Ethernet nor an SD reader on the bench. On
   that board the demo can show the bootloader choosing slot A, and slot B
   after it is programmed and selected through the debugger, but not an
   update installing itself. The H563 HIL suite keeps covering updates with
   the shared bootloader.
2. **Boards outside the app's source tree** (a board shared by several
   products, as its own subproject) are not covered: the app's `files()`
   cannot reach into a subproject either. A board package would declare the
   dependencies itself; that can follow once one exists.

## Open questions

1. **Where CubeMX output lives** (settled for new boards in phase 3): each
   board directory keeps its generated `Core/` and `.ioc`, and a committed
   script, the directory's `cubemx.txt`, rebuilds the `.ioc`. The H563 and H755 moved to
   scripts as well, so every board's `.ioc` now comes from a script.
