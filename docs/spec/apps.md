# Applications

Part of the [specifications](README.md). The rationale, the migration from
the old starters and the open questions are in
[the applications design](../design/apps.md).

An application (an app) is its own Meson project. Tasuki is a subproject of
the app and builds the firmware: Meson has no user-defined functions, so the
project that calls `executable()` must hold the firmware recipe, and Tasuki
holds it once for every app. Every example under `examples/` is an app built
this way.

## Contents

- [The shape of an app](#the-shape-of-an-app)
- [The target section](#the-target-section)
- [Features from devices](#features-from-devices)
- [Feature resolution](#feature-resolution)
- [Variants](#variants)
- [Configuring with tools/app.py](#configuring-with-toolsapppy)
- [What Tasuki builds](#what-tasuki-builds)
- [An app's own board](#an-apps-own-board)
- [Host applications](#host-applications)
- [In-repository examples](#in-repository-examples)

## The shape of an app

```text
my-app/
  app.io.yaml               # target and hardware
  appmain.cpp               # application code (any number of sources)
  meson.build               # registers the sources, hands them to Tasuki
  subprojects/tasuki.wrap   # pins Tasuki to a commit
```

`python3 tools/app.py new DIRECTORY` creates this layout from Counter.
`--example blinky` and `--example storage` select the board examples.
Run it from a Tasuki Git checkout. It takes the starter files from the
checkout's HEAD, checks out that commit locally under `subprojects/tasuki`,
and pins the wrap to the same commit in the public Tasuki repository.
Commit the wrap with your project. In a fresh clone, run `meson subprojects
download tasuki` before setup. Publish the pin so others can fetch it: the
command warns when the commit is on none of the checkout's remote branches. The
new directory's name supplies the Meson project and program name. The command
prints the build commands and refuses an existing directory.

`meson.build` is boilerplate apart from the name and the sources:

```meson
project('my-app', ['c', 'cpp'], meson_version: '>=1.3',
  default_options: ['cpp_std=c++20', 'cpp_eh=none', 'warning_level=3'])
meson.override_dependency('tasuki-app', declare_dependency(
  sources: files('appmain.cpp'), include_directories: include_directories('.')))
if meson.get_external_property('tasuki_board_directory', '') != ''
  foreach part : ['firmware', 'boot']       # an app's own board (below)
    meson.override_dependency('tasuki-board-' + part, declare_dependency(
      sources: files(meson.get_external_property('tasuki_board_' + part + '_sources')),
      include_directories: include_directories(
        meson.get_external_property('tasuki_board_includes'))))
  endforeach
endif
tasuki = subproject('tasuki', default_options: [
  'app_name=my-app',
  'app_description=' + meson.current_source_dir() / 'app.io.yaml',
])
foreach image : tasuki.get_variable('app_images')     # images at the top
  custom_target(input: image, output: '@PLAINNAME@',
    command: tasuki.get_variable('app_image_copy'), build_by_default: true)
endforeach
configure_file(input: tasuki.get_variable('app_build_config'),
  output: 'build-config.json', copy: true)             # the build's manifest
foreach name, command : tasuki.get_variable('programming_commands')
  run_target(name, command: command)   # flash, flash-openocd, flash-plan
endforeach
```

A host app has no board and no programming commands, so it omits the board
block and the last loop. The board block does nothing for a Tasuki board;
for [an app's own board](#an-apps-own-board) it hands the board's code to
Tasuki.

- Meson's sandbox stops a subproject from naming the app's files. The app's
  sources therefore travel as the dependency `tasuki-app`, which must be
  registered before `subproject('tasuki', ...)` is called, and the
  description travels as an absolute path in `app_description`.
- `app_name` names the firmware (`<app_name>.elf`). An app build without it
  is an error.
- Anything else the app builds or finds (a library, generated sources) is
  registered with `meson.override_dependency()` under a name listed in
  `app_dependencies`. Tasuki calls `dependency(name)` for each and links it
  into the firmware.
- The app stays an ordinary Meson project: its own libraries, tests,
  subprojects and targets are its business.
- Tasuki provides default `appmain.h` (which the board's `main.c` includes)
  and `platform/stm32/app_types.hpp` (`app::Event` and `app::Platform` for
  generated code). An app overrides either by having its own.

### Optional board console startup

A board may offer application startup helpers. The Nucleo boards expose
`board_console.hpp` for apps with generated IO and a console. Use
`board::console::io` for device access and `MakeApplication(modules...)` in
that namespace to construct the application after its modules, at file scope.
Call `board::console::Run(application)` once from `appmain()`. It
initializes the platform timer, runs the IO runtime, board commands, listed
modules and terminal, then stops the terminal
and quiesces the platform if dispatch returns. Route the Nucleo TIM2 vector
to `board::console::TimerInterrupt()`. Application-specific vectors stay with
their devices. Apps with different startup or shutdown requirements can
compose `Application` directly. A board can supply its own helper or omit it.

## The target section

`app.io.yaml` names its target in one top-level section, read by
`tools/target.py` before the IO checker runs:

```yaml
schema: tasuki-io/1
target:
  board: nucleo-h533re      # a Tasuki board, or a path to the app's own board;
                            # or `platform: host` / `fake`
  fixture: bench-h533       # optional
  features: [health]        # optional: features no device implies
  bootloader: false         # optional; only a board with an A/B layout may say true
devices:
  console: {compatible: tasuki/console, port0: vcp, port1: usb}
  oled: {compatible: solomon/ssd1306, bus: i2c1 @ 0x3c}
```

- Allowed keys are `board`, `platform`, `fixture`, `features` and
  `bootloader`. `derive_features` was removed and is an error.
- `platform` is `stm32`, `host` or `fake`. It defaults to `stm32` when a
  `board` is named and to `host` otherwise. An STM32 target must name a
  board.
- A description without `target:` takes it from the first description it
  includes that has one (a variant overlaying the app's own).
- The app does not include the board's IO file. Tasuki adds the board's
  `board.io.yaml`, and the fixture's IO file, to the IO checker's inputs.
- The IO checker validates `target:`'s keys and otherwise ignores it.

## Features from devices

Describing the hardware and also listing features would let the two
disagree, so a device turns on the features it needs:

- A feature's `implied_by` list in `targets/features.yaml` names the binding
  compatibles that imply it: `st/stm32-usart` implies `uart`, and
  `tasuki/lwip-tcp` implies `tcp`.
- The devices that count are those present for the build: the app's, the
  fixture's and the board's own parts, as the IO checker resolves them, with
  `when:` conditions and overlays applied for the features so far. A board's
  `optional` nodes (its buses) count only when something uses them, and a
  device its own `when:` removes needs nothing. An app's and a fixture's
  devices are followed first, so a feature names the device that uses a
  board node.
- A present device implies features through its binding. So does every
  board or fixture node it refers to, transitively: `port0: vcp` reaches the
  board's `vcp` node, and `bus: i2c1 @ 0x3c` reaches `i2c1`. A reference is
  the word before any space, `@` or `.`.
- A reference to a node that a `when: features has X` condition removed adds
  `X`: blinky's `port0: vcp` turns on `uart`, which brings the board's `vcp`.
- Derivation repeats until no feature is added (a fixed point). Each added
  feature records why: `implied by vcp (st/stm32-usart), via console`.
- Features that no device implies (`health`, `ota`, `fatfs`) stay in
  `target.features`.
- A description that builds many combinations chooses its nodes with
  `when:`, so they imply nothing by themselves. The console example gives
  each console port with an overlay (`set: {node: console, port0: vcp}`,
  `when: features has uart`) and lists no features of its own.

## Feature resolution

A build's features come from two places, the app's description and the
command line, and nothing is added by default:

1. `target.features`.
2. The features the devices imply, unless derivation is off.
3. The `features` option (`tools/app.py --features`, `-Dtasuki:features`),
   which only adds. Nothing removes a feature: to build less, change the
   description or choose a [variant](#variants).
4. Each feature's required features, transitively (`tcp` brings `net`).

The result is resolved as for any build ([targets](targets.md#resolution)):
a feature the board cannot meet is refused, with the reason. Each feature
keeps its source (`target.features`; `implied by vcp (st/stm32-usart), via
console`; `--features`; `required by tcp`). `tools/app.py setup` and the
Meson configure print them, and `build-config.json` records them as
`feature_sources`.

The `board`, `fixture` and `bootloader` options override the description.
An empty `board` option means the description's board.

## Variants

A variant is another description beside the app's `app.io.yaml`, named
`<name>.io.yaml`. It includes `app.io.yaml` (and may overlay or add to it)
and has its own `target:`; a variant without `target:` takes the included
description's. Its devices are the included ones plus its own. Variants
replace named feature sets: the console example's `console`, `network`,
`storage`, `hil` and `full` variants each list a set, and `bitbang` swaps
I2C1's provider.

```yaml
# examples/stm32_console/hil.io.yaml
schema: tasuki-io/1
target: {board: nucleo-h563zi, features: [uart, usb, health, net, tcp, ota], bootloader: true}
include: [app.io.yaml]
```

## Configuring with tools/app.py

```sh
python3 subprojects/tasuki/tools/app.py setup BUILD --app DIR[/VARIANT.io.yaml] \
  [--board B] [--fixture F] [--features A,B] [--bootloader] \
  [--probe-serial S] [--logging | --no-logging] [--openocd P] \
  [--cubeprogrammer P] [--version-build N] [-- MESON_OPTIONS...]
meson compile -C BUILD
```

- **Overrides:** `--board`, `--fixture` and `--bootloader` override the
  description; `--features` adds to it.
- **Variants:** `--app` names the app's directory (its `app.io.yaml`) or a
  [variant](#variants) in it. The script passes the chosen description to
  Tasuki as `app_description`.
- **The report:** before configuring, the script prints each resolved feature
  and its source.
- **Tasuki options:** `--probe-serial`, `--logging`/`--no-logging`,
  `--openocd`, `--cubeprogrammer` and `--version-build` set the Tasuki
  options of the same names (`-Dtasuki:probe_serial` and so on). Like any
  Meson option they persist across reconfigures until set again, except
  when a board change deletes the build. Anything else goes after `--`.
- **Kept options:** reconfiguring an existing build prints each Tasuki
  option it keeps from an earlier setup at a value other than its default,
  unless this setup sets it (`Kept from an earlier setup ...: --probe-serial
  0043001A3433510E37363934`). The options every setup sets (board, fixture,
  features, bootloader, the description) and those the app's project sets
  are not listed.
- **The resolved target:** the script writes it to `BUILD/tasuki-target.ini`
  as machine-file properties: `tasuki_platform`, `tasuki_target_board`,
  `tasuki_fixture`, `tasuki_fixture_has`, `tasuki_features`,
  `tasuki_bootloader` and `tasuki_description` (the chosen description). An
  app composes itself from these with `meson.get_external_property()`. A
  build cannot `fs.read()` its own build directory.
- **CPU flags:** for STM32 targets the script writes
  `BUILD/tasuki-board.ini`, which gives the board's CPU flags to every
  project in the build, and configures with `meson/arm-none-eabi.ini` and
  that file. Tasuki fails the configure if that file's board differs from the
  one it resolves.
- **Changing board:** Meson keeps the cross files a build was first
  configured with, so a board change deletes BUILD and configures it afresh.
  Pass any `-D` options again.

## What Tasuki builds

With `app_description` set, Tasuki builds the app instead of its own checks:

1. It resolves the target and configures the platform.
2. It runs the IO checker on the description, producing `io.hpp`,
   `io_report.txt`, `io.json` and graphs of the description.
3. It links what the resolved features need. `apps/app/meson.build` maps each
   feature to its Tasuki libraries. The composition (which modules exist, and
   interrupt routes) is the app's own.
4. It compiles the app's sources with the board's flags, include paths and
   generated headers. The images are `<app_name>.elf`, `.hex` and `.bin`.
   With the bootloader there are also slot B (`<app_name>-b.elf` and
   `.bin`), the update package (`application.ota`) and the factory image
   (`factory.hex`, including a second core's fixed image). Tasuki exports
   them as `app_images`, with `app_image_copy`, and the app's loop above
   copies them to the top of its build directory. The link maps stay with
   Tasuki's outputs.
5. It defines the programming commands (`flash`, `flash-openocd`,
   `flash-plan`), exported as `programming_commands`. A run target defined
   inside a subproject is not reachable from the app's build directory, so
   the app defines the run targets with the loop above.
6. It writes per-image memory reports and `memory-summary.md`.
7. It writes `build-config.json` when the build is configured, exported as
   `app_build_config`, and the app's `configure_file()` above copies it to
   the top of its build directory (`BUILD/build-config.json`). It records
   the app, board (and `board_directory` for an app's own board), bootloader, logging, features and their sources, fixture
   and fixture facts, and `artifacts`, each artifact's path by name
   (`firmware`, and on STM32 `hex`, `bin`, `map`, `version`,
   `boot_version`, and with the bootloader `slot_b`, `slot_b_bin`,
   `slot_b_map`, `package`, `factory`, `bootloader`, `boot_layout`;
   `second_core` on the H755). The paths are where Tasuki built each
   artifact. Tools and the HIL harness read `BUILD/build-config.json` and
   find artifacts there, never by the build layout. A host app's has the
   same keys, with only `firmware` among its artifacts.

Tasuki's own build (no `app_description`) is for developing Tasuki: the
libraries, tests, ARM compile checks and the bootloader. It makes no
application firmware and has no programming targets; anything that runs on
a board is an app build.

The explicit `otp_programming` option reaches app code as
`TASUKI_OTP_PROGRAMMING`.

## An app's own board

A product's board can live in the product's repository: `target.board` (or
`--board`) is then a path to a board directory, relative to the description
(or, for `--board`, to the current directory):

```yaml
target: {board: boards/acme-h533, bootloader: true}
```

Tasuki's board names never contain `/`, so a path cannot be mistaken for
one. The directory is a board directory as described in the
[targets specification](targets.md#boards), with these rules:

- **Its name is the directory's.** `board.yaml`'s `board:` must match it, and
  it must not be a Tasuki board's name.
- **It lives in the app's source tree,** so the app's `meson.build` can name
  its files.
- **Its chip is one Tasuki describes** (`targets/chips/`), single-core. A
  dual-core board's second image needs board Meson code Tasuki would run,
  which is not supported for an app's board.
- **Its system file calls `tasuki_set_vector_table()`** instead of setting
  VTOR (`SCB->VTOR = FLASH_BASE | VECT_TAB_OFFSET;` in CubeMX's file). Tasuki
  patches that line in its own boards; it cannot take an app's file as a
  build input. The configure fails, naming the line, if the file still sets
  VTOR.
- **No board `meson.build`.** What `board.yaml` cannot say is the app's own
  Meson code.

How it is built:

- `tools/app.py` passes the board to Tasuki as its absolute directory and
  writes its code into `BUILD/tasuki-target.ini`, with paths relative to the
  app's directory: `tasuki_board_directory`,
  `tasuki_board_firmware_sources` (the `build:` sources for the selected
  features, the startup file and the system file),
  `tasuki_board_boot_sources` (the startup and system files) and
  `tasuki_board_includes`.
- The board block in the app's `meson.build` declares those as the
  dependencies `tasuki-board-firmware` and `tasuki-board-boot`. Meson's
  sandbox lets a subproject read the app's files and name them in link
  arguments, but not compile them or use them as build inputs. Without the
  block the configure fails and says to add it.
- Tasuki compiles the board's code into the firmware from
  `tasuki-board-firmware` and reads the linker script and system file by
  path. With the bootloader, the H5 family bootloader
  (`apps/bootloader/stm32h5/`) takes the board's startup and system files
  from `tasuki-board-boot`, and logs on the board's `vcp` console when that
  is USART1, USART2 or USART3.
- Every tool that takes `--board` (`tools/target.py`, `tools/boot_layout.py`,
  `tools/cubemx.py`) takes the directory too.

[`tasuki-app`](https://github.com/djacobow/tasuki-app) is a product laid out
this way, and `tests/apps/test_own_board.py` builds blinky with a copy of
the NUCLEO-H533RE as its own board, with and without the bootloader.

## Host applications

With `platform: host` (or `fake`), the app's sources are linked against
Tasuki's core, console and platform libraries into one executable, with no
images or programming targets. Host descriptions cannot list devices yet.
App tests need no Tasuki option: the app's own `meson.build` defines them
after calling Tasuki, against the dependencies Tasuki exports (`tasuki-core`,
`tasuki-console`, `tasuki-host`, `tasuki-fake`), as `examples/counter` does.

## In-repository examples

Each example is an app directory whose `subprojects/tasuki` is a committed
symlink to the repository root instead of a wrap. Tasuki's own build does not
build examples; `tests/apps` builds and runs each as a standalone project,
and CI builds them. Tools that walk the tree must not follow the symlink,
which would loop (`tools/check.py`'s `rglob` does not follow symlinked
directories).
