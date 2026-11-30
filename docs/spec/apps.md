# Applications

Part of the [specifications](README.md). The rationale, the migration from
the old starters and the open questions are in
[the applications design](../design/apps.md).

## Contents

- [APP-001 Scope](#app-001)
- [APP-002 Application layout](#app-002)
  - [APP-003 Optional board console startup](#app-003)
- [APP-004 The target section](#app-004)
- [APP-005 Features from devices](#app-005)
- [APP-006 Feature resolution](#app-006)
- [APP-007 Variants](#app-007)
- [APP-008 Configuring with tools/app.py](#app-008)
- [APP-009 Application build outputs](#app-009)
- [APP-010 An app's own board](#app-010)
- [APP-011 Host applications](#app-011)
- [APP-012 In-repository examples](#app-012)

<a name="scope"></a>
<a name="app-001"></a>

## APP-001 Scope

<a name="app-001-01" href="#app-001-01">APP-001-01</a> Each application is a Meson project that consumes Tasuki as a subproject.
Tasuki defines the shared firmware build recipe. The applications under
`examples/` use the same build interface as downstream applications.

<a name="the-shape-of-an-app"></a>
<a name="app-002"></a>

## APP-002 Application layout

```text
my-app/
  app.io.yaml               # target and hardware
  appmain.cpp               # application code (any number of sources)
  meson.build               # registers the sources, hands them to Tasuki
  subprojects/tasuki.wrap   # pins Tasuki to a commit
```

<a name="app-002-01" href="#app-002-01">APP-002-01</a> `python3 tools/app.py new DIRECTORY` creates this layout from Counter.
`--example blinky` and `--example storage` select the board examples.
Run it from a Tasuki Git checkout. It takes the starter files from the
checkout's HEAD, checks out that commit locally under `subprojects/tasuki`,
and pins the wrap to the same commit in the public Tasuki repository.
Commit the wrap with your project. In a fresh clone, run `meson subprojects
download tasuki` before setup. Publish the pin so others can fetch it: the
command warns when the commit is on none of the checkout's remote branches. The
new directory's name supplies the Meson project and program name. The command
prints the build commands and refuses an existing directory.

<a name="app-002-02" href="#app-002-02">APP-002-02</a> `meson.build` is boilerplate apart from the name and the sources:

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

<a name="app-002-03" href="#app-002-03">APP-002-03</a> A host app has no board and no programming commands, so it omits the board
block and the last loop. The board block does nothing for a Tasuki board;
for [an app's own board](#app-010) it hands the board's code to
Tasuki.

- <a name="app-002-04" href="#app-002-04">APP-002-04</a> Meson's sandbox stops a subproject from naming the app's files. The app's
  sources therefore travel as the dependency `tasuki-app`, which must be
  registered before `subproject('tasuki', ...)` is called, and the
  description travels as an absolute path in `app_description`.
- <a name="app-002-05" href="#app-002-05">APP-002-05</a> `app_name` names the firmware (`<app_name>.elf`). An app build without it
  is an error.
- <a name="app-002-06" href="#app-002-06">APP-002-06</a> Anything else the app builds or finds (a library, generated sources) is
  registered with `meson.override_dependency()` under a name listed in
  `app_dependencies`. Tasuki calls `dependency(name)` for each and links it
  into the firmware.
- <a name="app-002-07" href="#app-002-07">APP-002-07</a> The app stays an ordinary Meson project: its own libraries, tests,
  subprojects and targets are its business.
- <a name="app-002-08" href="#app-002-08">APP-002-08</a> Tasuki provides default `appmain.h` (which the board's `main.c` includes)
  and `platform/stm32/app_types.hpp` (`app::Event` and `app::Platform` for
  generated code). An app overrides either by having its own.

<a name="optional-board-console-startup"></a>
<a name="app-003"></a>

### APP-003 Optional board console startup

<a name="app-003-01" href="#app-003-01">APP-003-01</a> A board may offer application startup helpers. The Nucleo boards expose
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

<a name="the-target-section"></a>
<a name="app-004"></a>

## APP-004 The target section

<a name="app-004-01" href="#app-004-01">APP-004-01</a> `app.io.yaml` names its target in one top-level section, read by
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

- <a name="app-004-02" href="#app-004-02">APP-004-02</a> Allowed keys are `board`, `platform`, `fixture`, `features` and
  `bootloader`. `derive_features` was removed and is an error.
- <a name="app-004-03" href="#app-004-03">APP-004-03</a> `platform` is `stm32`, `host` or `fake`. It defaults to `stm32` when a
  `board` is named and to `host` otherwise. An STM32 target must name a
  board.
- <a name="app-004-04" href="#app-004-04">APP-004-04</a> A description without `target:` takes it from the first description it
  includes that has one (a variant overlaying the app's own).
- <a name="app-004-05" href="#app-004-05">APP-004-05</a> The app does not include the board's IO file. Tasuki adds the board's
  `board.io.yaml`, and the fixture's IO file, to the IO checker's inputs.
- <a name="app-004-06" href="#app-004-06">APP-004-06</a> The IO checker validates `target:`'s keys and otherwise ignores it.

<a name="features-from-devices"></a>
<a name="app-005"></a>

## APP-005 Features from devices

<a name="app-005-01" href="#app-005-01">APP-005-01</a> Describing the hardware and also listing features would let the two
disagree, so a device turns on the features it needs:

- <a name="app-005-02" href="#app-005-02">APP-005-02</a> A feature's `implied_by` list in `targets/features.yaml` names the binding
  compatibles that imply it: `st/stm32-usart` implies `uart`, and
  `tasuki/lwip-tcp` implies `tcp`.
- <a name="app-005-03" href="#app-005-03">APP-005-03</a> The devices that count are those present for the build: the app's, the
  fixture's and the board's own parts, as the IO checker resolves them, with
  `when:` conditions and overlays applied for the features so far. A board's
  `optional` nodes (its buses) count only when something uses them, and a
  device its own `when:` removes needs nothing. An app's and a fixture's
  devices are followed first, so a feature names the device that uses a
  board node.
- <a name="app-005-04" href="#app-005-04">APP-005-04</a> A present device implies features through its binding. So does every
  board or fixture node it refers to, transitively: `port0: vcp` reaches the
  board's `vcp` node, and `bus: i2c1 @ 0x3c` reaches `i2c1`. A reference is
  the word before any space, `@` or `.`.
- <a name="app-005-05" href="#app-005-05">APP-005-05</a> A reference to a node that a `when: features has X` condition removed adds
  `X`: blinky's `port0: vcp` turns on `uart`, which brings the board's `vcp`.
- <a name="app-005-06" href="#app-005-06">APP-005-06</a> Derivation repeats until no feature is added (a fixed point). Each added
  feature records why: `implied by vcp (st/stm32-usart), via console`.
- <a name="app-005-07" href="#app-005-07">APP-005-07</a> Features that no device implies (`health`, `ota`, `fatfs`) stay in
  `target.features`.
- <a name="app-005-08" href="#app-005-08">APP-005-08</a> A description that builds many combinations chooses its nodes with
  `when:`, so they imply nothing by themselves. The console example gives
  each console port with an overlay (`set: {node: console, port0: vcp}`,
  `when: features has uart`) and lists no features of its own.

<a name="feature-resolution"></a>
<a name="app-006"></a>

## APP-006 Feature resolution

<a name="app-006-01" href="#app-006-01">APP-006-01</a> A build's features come from two places, the app's description and the
command line, and nothing is added by default:

1. <a name="app-006-02" href="#app-006-02">APP-006-02</a> `target.features`.
2. <a name="app-006-03" href="#app-006-03">APP-006-03</a> Features implied by devices present in the application, board and selected fixture.
3. <a name="app-006-04" href="#app-006-04">APP-006-04</a> The `features` option (`tools/app.py --features`, `-Dtasuki:features`),
   which only adds. Nothing removes a feature: to build less, change the
   description or choose a [variant](#app-007).
4. <a name="app-006-05" href="#app-006-05">APP-006-05</a> Each feature's required features, transitively (`tcp` brings `net`).

<a name="app-006-06" href="#app-006-06">APP-006-06</a> The result is resolved as for any build ([targets](targets.md#tgt-013)):
a feature the board cannot meet is refused, with the reason. Each feature
keeps its source (`target.features`; `implied by vcp (st/stm32-usart), via
console`; `--features`; `required by tcp`). `tools/app.py setup` and the
Meson configure print them, and `build-config.json` records them as
`feature_sources`.

<a name="app-006-07" href="#app-006-07">APP-006-07</a> An explicit board or fixture selection overrides the description. An empty
selection uses the description’s value. The bootloader is enabled when either
the description or the setup command requests it.

<a name="variants"></a>
<a name="app-007"></a>

## APP-007 Variants

<a name="app-007-01" href="#app-007-01">APP-007-01</a> A variant is another description beside the app's `app.io.yaml`, named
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

<a name="configuring-with-toolsapppy"></a>
<a name="app-008"></a>

## APP-008 Configuring with tools/app.py

```sh
python3 subprojects/tasuki/tools/app.py setup BUILD --app DIR[/VARIANT.io.yaml] \
  [--board B] [--fixture F] [--features A,B] [--bootloader] \
  [--probe-serial S] [--logging | --no-logging] [--openocd P] \
  [--cubeprogrammer P] [--version-build N] [-- MESON_OPTIONS...]
meson compile -C BUILD
```

- <a name="app-008-01" href="#app-008-01">APP-008-01</a> **Overrides:** `--board`, `--fixture` and `--bootloader` override the
  description; `--features` adds to it.
- <a name="app-008-02" href="#app-008-02">APP-008-02</a> **Variants:** `--app` names the app's directory (its `app.io.yaml`) or a
  [variant](#app-007) in it. The script passes the chosen description to
  Tasuki as `app_description`.
- <a name="app-008-03" href="#app-008-03">APP-008-03</a> **The report:** before configuring, the script prints each resolved feature
  and its source.
- <a name="app-008-04" href="#app-008-04">APP-008-04</a> **Tasuki options:** `--probe-serial`, `--logging`/`--no-logging`,
  `--openocd`, `--cubeprogrammer` and `--version-build` set the Tasuki
  options of the same names (`-Dtasuki:probe_serial` and so on). Like any
  Meson option they persist across reconfigures until set again, except
  when a board change deletes the build. Anything else goes after `--`.
- <a name="app-008-05" href="#app-008-05">APP-008-05</a> **Kept options:** reconfiguring an existing build prints each Tasuki
  option it keeps from an earlier setup at a value other than its default,
  unless this setup sets it (`Kept from an earlier setup ...: --probe-serial
  0043001A3433510E37363934`). The options every setup sets (board, fixture,
  features, bootloader, the description) and those the app's project sets
  are not listed.
- <a name="app-008-06" href="#app-008-06">APP-008-06</a> **The resolved target:** the script writes it to `BUILD/tasuki-target.ini`
  as machine-file properties: `tasuki_platform`, `tasuki_target_board`,
  `tasuki_fixture`, `tasuki_fixture_has`, `tasuki_features`,
  `tasuki_bootloader` and `tasuki_description` (the chosen description). An
  app composes itself from these with `meson.get_external_property()`. A
  build cannot `fs.read()` its own build directory.
- <a name="app-008-07" href="#app-008-07">APP-008-07</a> **CPU flags:** for STM32 targets the script writes
  `BUILD/tasuki-board.ini`, which gives the board's CPU flags to every
  project in the build, and configures with `meson/arm-none-eabi.ini` and
  that file. Tasuki fails the configure if that file's board differs from the
  one it resolves.
- <a name="app-008-08" href="#app-008-08">APP-008-08</a> **Changing board:** Meson keeps the cross files a build was first
  configured with, so a board change deletes BUILD and configures it afresh.
  Pass any `-D` options again.

<a name="what-tasuki-builds"></a>
<a name="app-009"></a>

## APP-009 Application build outputs

<a name="app-009-01" href="#app-009-01">APP-009-01</a> With `app_description` set, Tasuki builds the app instead of its own checks:

1. <a name="app-009-02" href="#app-009-02">APP-009-02</a> It resolves the target and configures the platform.
2. <a name="app-009-03" href="#app-009-03">APP-009-03</a> It runs the IO checker on the description, producing `io.hpp`,
   `io_report.txt`, `io.json` and graphs of the description.
3. <a name="app-009-04" href="#app-009-04">APP-009-04</a> It links what the resolved features need. `apps/app/meson.build` maps each
   feature to its Tasuki libraries. The composition (which modules exist, and
   interrupt routes) is the app's own.
4. <a name="app-009-05" href="#app-009-05">APP-009-05</a> It compiles the app's sources with the board's flags, include paths and
   generated headers. The images are `<app_name>.elf`, `.hex` and `.bin`.
   With the bootloader there are also slot B (`<app_name>-b.elf` and
   `.bin`), the update package (`application.ota`) and the factory image
   (`factory.hex`, including a second core's fixed image). Tasuki exports
   them as `app_images`, with `app_image_copy`, and the app's loop above
   copies them to the top of its build directory. The link maps stay with
   Tasuki's outputs.
5. <a name="app-009-06" href="#app-009-06">APP-009-06</a> It defines the programming commands (`flash`, `flash-openocd`,
   `flash-plan`), exported as `programming_commands`. A run target defined
   inside a subproject is not reachable from the app's build directory, so
   the app defines the run targets with the loop above.
6. <a name="app-009-07" href="#app-009-07">APP-009-07</a> It writes per-image memory reports and `memory-summary.md`.
7. <a name="app-009-08" href="#app-009-08">APP-009-08</a> It writes `build-config.json` when the build is configured, exported as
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

<a name="app-009-09" href="#app-009-09">APP-009-09</a> Tasuki's own build (no `app_description`) is for developing Tasuki: the
libraries, tests, ARM compile checks and the bootloader. It makes no
application firmware and has no programming targets; anything that runs on
a board is an app build.

<a name="app-009-10" href="#app-009-10">APP-009-10</a> The explicit `otp_programming` option reaches app code as
`TASUKI_OTP_PROGRAMMING`.

<a name="an-apps-own-board"></a>
<a name="app-010"></a>

## APP-010 An app's own board

<a name="app-010-01" href="#app-010-01">APP-010-01</a> A product's board can live in the product's repository: `target.board` (or
`--board`) is then a path to a board directory, relative to the description
(or, for `--board`, to the current directory):

```yaml
target: {board: boards/acme-h533, bootloader: true}
```

<a name="app-010-02" href="#app-010-02">APP-010-02</a> Tasuki's board names never contain `/`, so a path cannot be mistaken for
one. The directory is a board directory as described in the
[targets specification](targets.md#tgt-005), with these rules:

- <a name="app-010-03" href="#app-010-03">APP-010-03</a> **Its name is the directory's.** `board.yaml`'s `board:` must match it, and
  it must not be a Tasuki board's name.
- <a name="app-010-04" href="#app-010-04">APP-010-04</a> **It lives in the app's source tree,** so the app's `meson.build` can name
  its files.
- <a name="app-010-05" href="#app-010-05">APP-010-05</a> **Its chip is one Tasuki describes** (`targets/chips/`), single-core. A
  dual-core board's second image needs board Meson code Tasuki would run,
  which is not supported for an app's board.
- <a name="app-010-06" href="#app-010-06">APP-010-06</a> **Its system file calls `tasuki_set_vector_table()`** instead of setting
  VTOR (`SCB->VTOR = FLASH_BASE | VECT_TAB_OFFSET;` in CubeMX's file). Tasuki
  patches that line in its own boards; it cannot take an app's file as a
  build input. The configure fails, naming the line, if the file still sets
  VTOR.
- <a name="app-010-07" href="#app-010-07">APP-010-07</a> **No board `meson.build`.** What `board.yaml` cannot say is the app's own
  Meson code.

<a name="app-010-08" href="#app-010-08">APP-010-08</a> How it is built:

- <a name="app-010-09" href="#app-010-09">APP-010-09</a> `tools/app.py` passes the board to Tasuki as its absolute directory and
  writes its code into `BUILD/tasuki-target.ini`, with paths relative to the
  app's directory: `tasuki_board_directory`,
  `tasuki_board_firmware_sources` (the `build:` sources for the selected
  features, the startup file and the system file),
  `tasuki_board_boot_sources` (the startup and system files) and
  `tasuki_board_includes`.
- <a name="app-010-10" href="#app-010-10">APP-010-10</a> The board block in the app's `meson.build` declares those as the
  dependencies `tasuki-board-firmware` and `tasuki-board-boot`. Meson's
  sandbox lets a subproject read the app's files and name them in link
  arguments, but not compile them or use them as build inputs. Without the
  block the configure fails and says to add it.
- <a name="app-010-11" href="#app-010-11">APP-010-11</a> Tasuki compiles the board's code into the firmware from
  `tasuki-board-firmware` and reads the linker script and system file by
  path. With the bootloader, the H5 family bootloader
  (`apps/bootloader/stm32h5/`) takes the board's startup and system files
  from `tasuki-board-boot`, and logs on the board's `vcp` console when that
  is USART1, USART2 or USART3.
- <a name="app-010-12" href="#app-010-12">APP-010-12</a> Every tool that takes `--board` (`tools/target.py`, `tools/boot_layout.py`,
  `tools/cubemx.py`) takes the directory too.

<a name="app-010-13" href="#app-010-13">APP-010-13</a> [`tasuki-app`](https://github.com/djacobow/tasuki-app) is a product laid out
this way, and `tests/apps/test_own_board.py` builds blinky with a copy of
the NUCLEO-H533RE as its own board, with and without the bootloader.

<a name="host-applications"></a>
<a name="app-011"></a>

## APP-011 Host applications

<a name="app-011-01" href="#app-011-01">APP-011-01</a> With `platform: host` (or `fake`), the app's sources are linked against
Tasuki's core, console and platform libraries into one executable, with no
images or programming targets. Host descriptions cannot list devices yet.
App tests need no Tasuki option: the app's own `meson.build` defines them
after calling Tasuki, against the dependencies Tasuki exports (`tasuki-core`,
`tasuki-console`, `tasuki-host`, `tasuki-fake`), as `examples/counter` does.

<a name="in-repository-examples"></a>
<a name="app-012"></a>

## APP-012 In-repository examples

<a name="app-012-01" href="#app-012-01">APP-012-01</a> Each example is an app directory whose `subprojects/tasuki` is a committed
symlink to the repository root instead of a wrap. Tasuki's own build does not
build examples; `tests/apps` builds and runs each as a standalone project,
and CI builds them. Tools that walk the tree must not follow the symlink,
which would loop (`tools/check.py`'s `rglob` does not follow symlinked
directories).
