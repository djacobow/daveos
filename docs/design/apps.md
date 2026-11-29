# Applications: one shape for every Tasuki app

**Status: design rationale.** The [applications specification](../spec/apps.md)
states the built behavior and wins where the two differ; this document keeps
the reasoning, the migration and the open questions. All six migration steps
are done: every example is an app configured by `tools/app.py`, and
`starters/` is gone. [What the prototype changed](#what-the-prototype-changed)
lists where the build departs from the proposal below. It followed the
[target configuration work](targets.md), which moved board and chip knowledge
into `targets/`; the "Today" section describes the starting point.
[Simpler feature selection](#proposal-simpler-feature-selection) and
[one way to build for a board](#proposal-one-way-to-build-for-a-board) are
built.

## Contents

- [Goals](#goals)
- [Today](#today)
- [The shape of an app](#the-shape-of-an-app)
- [The target section](#the-target-section)
- [Features from devices](#features-from-devices)
- [What Tasuki builds](#what-tasuki-builds)
- [In-repository examples](#in-repository-examples)
- [Host applications](#host-applications)
- [Testing and CI](#testing-and-ci)
- [Migration](#migration)
- [What the prototype changed](#what-the-prototype-changed)
- [Proposal: simpler feature selection](#proposal-simpler-feature-selection)
- [Proposal: one way to build for a board](#proposal-one-way-to-build-for-a-board)
- [Open questions](#open-questions)

## Goals

1. **An app is a description, its code, and a short `meson.build`.** The
   description (`app.io.yaml`) says which board it runs on and what is
   attached; the code is the application; `meson.build` lists the sources and
   hands both to Tasuki. Everything else (target resolution, IO generation,
   compiling against the board, images, programming targets, memory reports)
   is Tasuki's Meson.
2. **Users depend on Tasuki.** An application repository consumes Tasuki as a
   Meson subproject, pinned to a commit by a wrap file.
3. **Examples look like user apps.** Each example in the repository is a
   directory with the same three parts, built the way a user builds theirs.
   The difference is only how Tasuki arrives: a symlink instead of a wrap.
4. **Generated code where possible.** Apps use the IO checker's `gen::Io` for
   consoles, buses, devices and signals, rather than constructing drivers by
   hand.
5. **One shape for host and STM32 apps.**

Non-goals: changing the scheduler, module or IO APIs; supporting build
systems other than Meson.

## Today

| | STM32 starters (`starters/stm32*`) | Full example (`examples/stm32_console`) | Host examples and starter |
| --- | --- | --- | --- |
| Built by | its own project, Tasuki as a subproject | Tasuki's top-level build | Tasuki's build / own project |
| Board and features | `meson.options` and a fixed list in `meson.build` | Tasuki options | none |
| IO description | none: drivers built by hand | `app.io.yaml`, checked and generated | none |
| Build logic in the app | dependency fallbacks, objcopy, flash targets (~40 lines) | ~300 lines, including the generated composition | small |

Meson has no user-defined functions, so whichever project calls
`executable()` must contain the firmware logic. That is why the starters
repeat it, and why the only way to share it is for **Tasuki to build the
app**: the app tells Tasuki where its files are.

## The shape of an app

A user's repository:

```text
my-app/
  app.io.yaml               # target and hardware
  appmain.cpp               # application code (any number of sources)
  meson.build               # lists the sources, hands them to Tasuki
  subprojects/tasuki.wrap   # pins Tasuki to a commit
```

Its `meson.build` is fixed boilerplate apart from the name and source list:

```meson
project('my-app', ['c', 'cpp'], meson_version: '>=1.3')
meson.override_dependency('tasuki-app', declare_dependency(
  sources: files('appmain.cpp'), include_directories: include_directories('.')))
tasuki = subproject('tasuki', default_options: [
  'app_name=my-app',
  'app_description=' + meson.current_source_dir() / 'app.io.yaml',
])
foreach name, command : tasuki.get_variable('programming_commands')
  run_target(name, command: command)   # flash, flash-openocd, flash-plan
endforeach
```

Meson's sandbox keeps a subproject from naming the app's files, so the
sources travel as the `tasuki-app` dependency (compiled inside Tasuki's
firmware target) and the description's path as an option value.

Why a subproject: it is Meson's only way for one project to run another's
build files. The app stays an ordinary Meson project, so it keeps full control
of its own configuration: other libraries, other subprojects or system
packages, generated files, its own tests and targets. Tasuki only owns the
firmware recipe.

The app hands Tasuki anything it built or found through
`meson.override_dependency()`, which is global across a build: it registers
each under a name before calling `subproject('tasuki', …)` and lists the names
in `app_dependencies`; Tasuki calls `dependency(name)` for each and links it
into the firmware.

```meson
project('my-app', ['c', 'cpp'], meson_version: '>=1.3')
here = meson.current_source_dir()
protocol = static_library('protocol', 'protocol/codec.cpp')
meson.override_dependency('my-app-protocol',
  declare_dependency(link_with: protocol, include_directories: 'protocol'))
meson.override_dependency('tasuki-app', declare_dependency(sources: files('appmain.cpp')))
tasuki = subproject('tasuki', default_options: [
  'app_name=my-app',
  'app_description=' + here / 'app.io.yaml',
  'app_dependencies=my-app-protocol',
])
test('codec', executable('codec-test', 'protocol/codec_test.cpp',
  dependencies: dependency('my-app-protocol')))
```

Generated headers and sources travel the same way, as a
`declare_dependency(sources: …)`. The alternative, the app calling
`executable()` itself with a Tasuki dependency, gives more control but makes
every app repeat the post-link steps (images, programming targets, memory
report), which is what the starters do today.

Configure and build (as built in the prototype; see below):

```sh
meson subprojects download           # first time, for a wrap
python3 subprojects/tasuki/tools/app.py setup build [--board BOARD]
meson compile -C build
meson compile -C build flash-plan    # or flash, flash-openocd
```

`--board` overrides the description's board for trying another one without
editing the file.

## The target section

`app.io.yaml` gains one top-level section, read by `tools/target.py` before
the IO checker runs:

```yaml
schema: tasuki-io/1
target:
  board: nucleo-h533re      # platform/stm32/boards/; or `platform: host`
  fixture: bench-h533       # optional: targets/fixtures/
  features: [health]        # only features no device implies
  bootloader: false         # optional; A/B boards may say true
include: [$board]           # the board's board.io.yaml (shorthand, see below)
devices:
  console: {compatible: tasuki/console, port0: vcp, port1: usb}
  oled: {compatible: solomon/ssd1306, bus: i2c1 @ 0x3c}
signals:
  heartbeat: {to: mcu.PA5, active: high}
```

- `target:` is the single place an app names its board. Today's `board`,
  `fixture`, `features` and `bootloader` options remain as overrides.
- A board-include shorthand (`$board`, standing for the board's
  `board.io.yaml`) replaces today's long relative include path, which would
  differ between a user repository and an example.
- The IO checker ignores `target:` beyond validating its keys, and the
  existing `--set` variables (`board`, `features`) keep working for
  descriptions that use `when:`.

## Features from devices

Listing features and also describing the hardware lets the two disagree.
Instead, a feature is pulled in by the description:

- A binding declares the feature it needs (`st/stm32-usart` needs `uart`,
  `st/stm32-usb` needs `usb`, `solomon/ssd1306` needs `ssd1306`,
  `tasuki/lwip-tcp` needs `net` and `tcp`).
- A node is present if it has no `when:`, or its `when:` holds. Board nodes
  are conditional today (`vcp: {…, when: features has uart}`). A reference
  from a present node to a conditional one adds the feature the condition
  tests, so `port0: vcp` turns `uart` on.
- Features are resolved to a fixed point: start from `target.features`,
  evaluate, add the features present nodes need, repeat. `when:` conditions
  only test `features has …`, so this terminates.
- The result goes through `targets/features.yaml` as today, so a board still
  refuses what it cannot support, with the reason.

Features that no device implies (`health`, `ota`, `fatfs`, logging) stay in
`target.features`. The full console example, which builds many feature
combinations from one description using `when:`, keeps working: its
conditions decide which nodes exist, and derivation only adds what present
nodes need.

## What Tasuki builds

When `app_description` is set, Tasuki's top-level `meson.build`:

1. Reads `target:` (`tools/target.py meson --app <description>`), resolves
   board, fixture and features, and configures the platform as today.
2. Runs the IO checker on the description and generates `io.hpp`.
3. Links the dependencies the resolved features need: today's `components`
   table in `examples/stm32_console/meson.build` moves into Tasuki
   (`platform/stm32/app/` or similar) as the mapping from features to
   libraries, interrupt routes and HAL components.
4. Compiles the app's sources with the board's flags, include paths and
   generated headers, producing `<app_name>.elf`, `.hex`, `.bin` and `.map`,
   and, with a bootloader, slot B, the update package and the factory image.
5. Defines `flash`, `flash-openocd` and `flash-plan`, the memory report and
   `build-config.json`, which also records the paths of every artifact so
   tests do not hard-code build layouts.

The app's code is ordinary C++: `appmain.cpp` includes `io.hpp`, constructs
`gen::Io`, and registers its modules explicitly. Generated module lists
(today's `composition.hpp`) stay available as an option for the full example,
which needs one source to cover many feature sets; small apps do not use it.

## In-repository examples

Every example becomes an app directory under `examples/`:

```text
examples/blinky/
  app.io.yaml
  appmain.cpp
  meson.build
  subprojects/tasuki -> ../../..     # committed symlink, instead of a wrap
```

It is built exactly as a user's app is:

```sh
meson setup build/blinky examples/blinky --cross-file meson/stm32.ini
meson compile -C build/blinky
```

Tasuki's own top-level build no longer builds examples; it builds the
libraries, platforms, tools and tests. A small script (or a Meson
`run_target` in Tasuki) can configure and build every example for CI and for
developers.

The symlink makes a loop (`examples/blinky/subprojects/tasuki` is the
repository root). Meson does not follow it unless asked, `find` and `grep -r`
do not follow symlinks, and `tools/check.py`'s file walk must skip
`subprojects/`.

The starters disappear as a separate concept: an example *is* a starter. Copy
its directory, replace the symlink with a wrap, and it is a new project.

## Host applications

The same shape, with `target: {platform: host}` (or `fake`). A description may
then have no devices. App tests need no Tasuki option: the app's own
`meson.build` defines them after calling Tasuki, against the dependencies
Tasuki exports (`tasuki-fake`, `tasuki-core`), as `examples/counter` does.

## Testing and CI

- CI builds each example as its own project, as the starter tests do today,
  with and without the pinned wrap (the `--starter-pinned` lane becomes an
  example lane).
- HIL configurations name the example's build directory; the harness finds
  images through `build-config.json` instead of
  `build/…/examples/stm32_console/…` paths (`tests/hil/conftest.py`,
  `board.py`, `build_config.py`, `tools/verify_version.py`).
- Tasuki's own build keeps its unit tests, ARM compile checks and bootloader
  builds. The bootloader stays a Tasuki executable that app builds include
  when `bootloader: true`.

## Migration

Each step leaves everything building; the old path is removed last.

1. **Machinery.** `target:` in the IO schema; `target.py --app`; feature
   derivation (with tests); Tasuki options `app_name`, `app_description`,
   `app_dependencies` (sources arrive as the `tasuki-app` dependency); the app build path, at
   first beside the existing example build. A test app that links an
   app-built library through `app_dependencies` proves that channel.
2. **A minimal STM32 example** (`examples/blinky`: UART console, LED signal,
   board commands) on every board, built in CI. Replaces `starters/stm32`.
   Done: its README carries the starter's user guidance (boards, vendor
   submodules, starting your own project from a copy).
3. **Host examples and the application starter** in the same shape,
   replacing `examples/hello`, `examples/console`, `examples/system` and
   `starters/application`. Done: the three are apps, `examples/counter`
   replaced the application starter (its test is the app's own), Tasuki's
   tests still compile their sources as smoke tests (`tests/examples`), and
   `tests/apps` builds and runs each as a standalone project.
4. **The storage starter** as an example using generated IO for its SD card.
   Done as `examples/storage`: its console comes from generated IO; the SD
   card keeps its library module (`card.hpp`), since there is no SD binding
   yet, so `sd` and `fatfs` are listed in `target.features`. With it,
   `starters/` and the starter test lane are removed (nothing is pinned in
   this repository any more).
5. **The full console example**, the largest and most tested: move its
   component table into Tasuki, build it as an app, repoint HIL and CI, and
   run the full H563, H755 and small-board HIL suites. Done, with these
   decisions:
   - The table's *library* column moved into Tasuki (`apps/app/meson.build`
     maps each feature to the libraries it needs); the *composition* (module
     members, interrupt-route sources) stayed in the example's own
     `meson.build`, since it is the app's.
   - To compose itself, the example reads the target `tools/app.py`
     resolved: the script writes `BUILD/tasuki-target.ini`, machine-file
     properties (`tasuki_features`, `tasuki_fixture_has`,
     `tasuki_bootloader`...) layered as a cross (or native) file, which Meson
     re-reads on reconfigure. A `fs.read()` of the build directory is not
     allowed.
   - `target.derive_features: false` turns off feature derivation for a
     description that picks nodes with `when:` (the example's console names
     every port). `--features` (and `-Dtasuki:features`) replace the
     description's list; `default` stands for the board's set.
   - `tools/app.py --profile NAME` takes features and the bootloader from
     `meson/profiles/NAME.ini`.
   - App builds support the bootloader: slot B, the update package and the
     factory image (with the H755's M4). The explicit `otp_programming`
     option reaches app code as `TASUKI_OTP_PROGRAMMING`.
   - Tasuki's own build no longer builds examples. The HIL harness, the
     version check and CI use the app layout (`subprojects/tasuki/apps/app`).
6. **Remove** the old example build in Tasuki's top-level `meson.build`, the
   `starters/` directory and its tests, and update the docs and guides. Done:
   the example build and `starters/` went with steps 4 and 5; the `examples`
   option, which by then only meant "build Nucleo board support", is gone, and
   `stm32_support` carries that meaning. Programming
   targets exist whenever the build made firmware.

## What the prototype changed

- **Sources travel as a dependency.** Meson's sandbox stops a subproject from
  naming the app's files (`files()`, a target's `input:`), so `app_sources`
  is gone: the app registers its sources and include directory as the
  dependency `tasuki-app` with `meson.override_dependency()`, and Tasuki links
  it. The description is passed to the IO checker as a path on its command
  line, which the sandbox allows; the checker's depfile tracks it.
- **No board include in the app's description.** Tasuki adds the board's
  `board.io.yaml` and the fixture's IO file with the checker's `--include`, so
  the `$board` shorthand is unnecessary.
- **Defaults for boilerplate headers.** Tasuki provides `appmain.h` (the
  board's `main.c` includes it) and `platform/stm32/app_types.hpp` (`app::Event`
  and `app::Platform` for generated code); an app overrides either by having
  its own.
- **A toolchain-only cross file.** `meson/stm32.ini` sets Tasuki options,
  which an app's top-level project does not have; apps use
  `meson/arm-none-eabi.ini`.
- **Programming targets.** Meson does not resolve an `alias_target` to a run
  target inside a subproject. In an app build Tasuki exports
  `programming_commands` and the app defines `flash`, `flash-openocd` and
  `flash-plan` with a three-line loop.
- **The `board` option defaults to empty**, meaning the description's board
  (or `nucleo-h563zi` for Tasuki's own builds), so `-Dtasuki:board=` can
  override an app.
- **A setup script gives every project the board's CPU flags.** Tasuki's
  `add_project_arguments` reaches only Tasuki, so a library the app builds
  (or another subproject it uses) was compiled for the wrong core and failed
  to link (`uses VFP register arguments`). `tools/app.py setup BUILD --app DIR
  [--board B]` reads `target:`, writes `BUILD/tasuki-board.ini` (the core's
  flags as global `c_args`/`cpp_args`/link arguments, and the board's name as
  a property) and runs `meson setup` with `meson/arm-none-eabi.ini` and that
  file. Tasuki fails the configure if the file's board differs from the one
  it resolves, and warns when an app build has no board file. Meson keeps the
  flags a build was first configured with, so a board change deletes the
  build directory and configures it afresh. An app that links its own static
  library through `app_dependencies` builds and links this way.

## Proposal: simpler feature selection

**Status: built.** Each feature's source is reported; `--features` adds;
requirements are always added; board defaults, `default`, profiles and the
`i2c-bitbang` feature are gone, replaced by console-example variants; and
`derive_features` is gone (step 3). Step 3 was built differently from the
plan below: instead of a console device per variant, derivation resolves the
description to a fixed point with `when:` and overlays applied, and the
console example adds each console port with a `when:` overlay. The
[applications specification](../spec/apps.md#feature-resolution) describes
the result.

### The problem

A build's features come from six places, and some of them add to the list
while others replace it:

| Source | Where | Effect |
| --- | --- | --- |
| Board defaults | `features.default` in `board.yaml` | What `default` expands to |
| The app | `target.features` in `app.io.yaml` | The base list |
| Devices | each binding's `implied_by` in `targets/features.yaml`, through the nodes the app's devices refer to | Added, unless `derive_features: false` |
| Requirements | `requires` in `targets/features.yaml` | Added in app builds; an error in Tasuki's own builds |
| Profiles | `meson/profiles/*.ini`, through `tools/app.py --profile` | Replace the base list |
| The command line | `--features`, `-Dtasuki:features` | Replace the base list, and a profile's |

Answering "why is `usb` in this build?" means reading all six. The rules
have already caused mistakes. `tools/app.py --help` said `--features` adds
when it replaces, and `--profile hil --features otp` silently built only
`otp`. `default` also means two things: in resolution it is the board's set,
but as the `--features` value it means "keep the description's list", which
may itself contain `default`.

### What the repository actually uses

Counted on 2026-11-29 in CI, the docs and the examples (design documents and
reviews excluded):

- **App builds** (`--features`, `-Dtasuki:features`): 19 uses.
  - 12 are `default,` plus additions, for example `default,ssd1306` or
    `default,net,tcp`.
  - 2 spell the default set out, plus additions.
  - 5 drop a default feature: `uart,health`, `usb,health`, `health` and
    `health,net,tcp` (twice). All 5 are in the console example's CI matrix,
    and all test which console transports are built.
- **Board defaults:** every board's `features.default` is
  `[uart, usb, health]`, except the G0's `[uart]` (it has no user USB
  connector). That is the console example's usual set, not a property of the
  board. `uart` and `usb` already follow from the console's ports, so only
  `health` adds anything.
- **Profiles:** all five (`console`, `network`, `storage`, `hil`, `full`)
  serve only the console example.
- **Real apps:** `examples/blinky` gets every feature from its devices, and
  `examples/storage` lists `[fatfs]` and gets the rest from its devices.
- **Tasuki's own builds** (`-Dfeatures`): 7 uses, all exact lists (host
  tests with `net,fatfs` or `fatfs`, or stale hints). Tasuki's own STM32
  build (`meson/stm32.ini`) takes the option's default, `[default]`, and so
  relies on board defaults to get `uart`, `usb` and `health` compiled.
- **A feature used as a variant:** `i2c-bitbang` only selects a different IO
  description (`examples/stm32_console/bitbang.io.yaml`, which includes
  `app.io.yaml` and overlays I2C1).

So almost every use adds to a list, and the only exact lists come from the
console example, which is a feature-combination test harness rather than a
typical app.

### Proposal

Two sources, one additive override, and requirements always added:

```text
features = requirements-closure(
    target.features                     # the app's description
  ∪ implied by the app's devices        # unless derive_features: false (for now)
  ∪ --features / -Dtasuki:features      # adds only
)
```

| Today | Proposed |
| --- | --- |
| Board `features.default`, `default_host` and the `default` keyword | **Removed.** Which features to use is the app's decision; a board keeps only what it cannot support (`unsupported`, and the peripherals features require) |
| `target.features` | **Kept** for what no device implies (`health`, `ota`, `fatfs`) |
| Features implied by devices | **Kept** |
| Requirements | **Always added**, in app builds and Tasuki's own builds alike, and reported |
| Profiles | **Removed.** They become variant descriptions in the console example |
| `--features` replaces | **`--features` adds.** No list is ever silently dropped; to build less, change the description or choose a variant |

Every build also reports where each feature came from, at configure time
(`tools/app.py setup` and the Meson configure message):

```text
uart       implied by console.port0 -> vcp (st/stm32-usart)
usb        implied by console.port1 -> usb (st/stm32-usb)
net        required by tcp
tcp        implied by console.port2 -> tcp1000 (tasuki/lwip-tcp)
health     target.features
otp        --features
```

`build-config.json` gains the same sources, so HIL failures that name a
missing feature can say why it was missing.

### The console example

The console example builds many feature combinations from one source, so it
needs exact lists. Under the proposal it gets them by having an empty base:

- Its `target.features` is empty. `--features uart,health` then builds exactly
  `uart` and `health`, which covers the 5 subtractive CI uses.
- Each profile becomes a variant description beside `app.io.yaml`
  (`hil.io.yaml`, `network.io.yaml` and so on). Each includes `app.io.yaml` and
  has its own `target:` with its features and bootloader. A description that
  includes another already works this way: `tools/target.py` reads the
  including description's `target:`, and the IO checker merges devices.
  `tools/app.py --app` would accept a description file as well as a directory
  (`--app examples/stm32_console/hil.io.yaml`).
- `i2c-bitbang` stops being a feature: `bitbang.io.yaml` is selected as a
  variant, like the others.
- `derive_features: false` stays for now. The example's console names every
  port (`vcp`, `usb`, `tcp1000`) and picks them with `when:` conditions, so
  derivation would turn every transport on. The second step below removes
  it.

### Tasuki's own builds

Without a description, Tasuki's own builds take an exact list from
`-Dfeatures`, whose default becomes empty. Tasuki's own STM32 build
(`meson/stm32.ini`) lists the features its library and ARM compile checks
need, instead of inheriting them from board defaults.

### Steps

1. **Report sources.** Print each resolved feature's source, and record it in
   `build-config.json`. No behavior change; useful on its own.
2. **Make `--features` additive and requirements always added.** Remove
   `default`, `default_host`, board `features.default` and profiles. Move the
   console example to an empty base and variant descriptions, and make
   `i2c-bitbang` a variant. Update `tools/target.py list` to show what a board
   supports instead of its defaults. Update CI, `docs/guides/testing.md`, the HIL
   conftest's hints, the targets and apps specifications, and
   `docs/reference.md`'s build-features table.
3. **Drop `derive_features`.** Give each console-example variant its own
   console device naming only its transports, so derivation can always be on
   and `when: features has …` no longer chooses the console's ports.

Step 2 is a breaking change to the command line and to `board.yaml`; there
are no known outside users.

### Decisions

1. **Variants sit beside `app.io.yaml`** as `<name>.io.yaml`, as
   `bitbang.io.yaml` already does.
2. **No removal syntax** (`-usb`) on the command line: the only subtractive
   uses are the console example's, which variants and an empty base cover.
3. **`health` is the app's choice.** With board defaults gone, an app that
   wants the watchdog lists `health`. Blinky and storage neither list it nor
   get it today (they do not list `default`) and stay that way; the console
   example's variants list it.

## Proposal: one way to build for a board

**Status: built.** The [applications specification](../spec/apps.md#what-tasuki-builds)
describes the result.

### The problem

There are two kinds of build, and the docs mix them:

- **Tasuki's own build** (`meson setup build/arm --cross-file meson/stm32.ini`)
  builds the libraries, unit tests, ARM compile checks and the bootloader.
  It makes no application firmware, yet still takes board options and, on
  the H755 with `stm32_support`, programming targets for the M4 image alone.
- **An app build** (`tools/app.py setup`) is the only way to get firmware.

They differ where a reader notices:

- **Option names:** `-Dprobe_serial` versus `-Dtasuki:probe_serial` (Meson
  prefixes a subproject's options).
- **Artifact paths:** an app's images land in
  `BUILD/subprojects/tasuki/apps/app/`, not at the top of `BUILD`.
- **The docs:** they still show own-build commands for board work, such as
  `meson configure build/h755 -Dfeatures=usb,health` in `docs/reference.md`,
  `-Dfeatures=default,sd,sd-dma,fatfs` in `docs/guides/storage.md`, the `-Dboard=`
  names in the board sections, and `-Dprobe_serial` in `docs/guides/testing.md`.

### Proposal

1. **One rule.** Tasuki's own build is for developing Tasuki: libraries,
   tests, ARM compile checks and the bootloader. Anything that runs on a
   board is an app build. Tasuki's own build has no programming targets.
2. **No `-Dtasuki:` for everyday options.** `tools/app.py setup` takes the
   options people set on an app build as flags: `--probe-serial`,
   `--logging`/`--no-logging`, `--openocd`, `--cubeprogrammer`,
   `--version-build`. Each becomes the prefixed Meson option, and the flags
   persist across reconfigures as Meson options do. `-- -Dtasuki:…` stays
   for anything else.
3. **Images where people look.** The app's images also appear at the top of
   its build directory (`BUILD/<app>.elf`, `.hex`, `.bin`, `.map`, and the
   A/B outputs). `build-config.json` records every artifact's path, as this
   design first proposed, and the HIL harness and `tools/verify_version.py`
   read the paths from it instead of knowing the layout.
4. **Docs show app builds.** Every board-facing command in the guides and
   the reference becomes an app build with `tools/app.py`. Own-build commands
   stay in `docs/guides/testing.md` and CI, labeled as such. Board names are given
   as `--board`, not `-Dboard=`.

### Steps

1. Add the `tools/app.py` flags and record artifact paths in
   `build-config.json`; move the harness and version check to the paths.
2. Put the images at the top of the app's build directory (see the open
   question), and remove programming targets from Tasuki's own build.
3. Convert the docs: the commands listed above, and a sweep for
   `-Dfeatures`, `-Dboard`, `-Dprobe_serial` and
   `subprojects/tasuki/apps/app` in guides.

### Decisions

1. **Images reach the top by copying.** Tasuki exports the list of images,
   and the app's `meson.build` copies them with a loop, as it already does for
   programming commands. Symlinks from `tools/app.py` were rejected: they
   dangle until the first build, and a plain `meson setup` gets none.

## Open questions

1. **Programming targets from a subproject.** `run_target`s defined inside
   Tasuki live in the subproject; check in step 1 how they are invoked from
   the app's build directory (`meson compile -C build flash` versus a
   subproject-qualified name), and whether the app needs a one-line
   re-export.
2. **Cross file before download.** With a wrap, `subprojects/tasuki/meson/stm32.ini`
   exists only after `meson subprojects download`. The alternatives are
   documenting that step (above) or keeping a copy of the cross file in each
   app.
3. **Artifact location.** Images built by the subproject land under
   `build/subprojects/tasuki/…`. Recording paths in `build-config.json`
   covers tools and tests; people may still want them at the top of the
   build directory.
4. **Composition.** Whether the full example keeps a generated module list
   (an opt-in Tasuki option) or moves to an explicit `appmain.cpp` with a
   few `#if`s for its feature combinations.
5. **Feature names on bindings.** Whether bindings name their feature
   directly, or `targets/features.yaml` maps `compatible` strings to
   features, keeping feature knowledge in one file.
