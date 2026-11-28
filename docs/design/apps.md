# Applications: one shape for every DaveOS app

**Status: steps 1 to 5 done.** `examples/blinky` builds on all five boards
(and runs on the NUCLEO-H533RE), configured by `tools/app.py`, and has
replaced `starters/stm32`; the host examples and `examples/counter` (which
replaced `starters/application`) and `examples/storage` (which replaced the
storage starter) are apps too, so `starters/` is gone;
[what the prototype changed](#what-the-prototype-changed) lists where it
departs from the proposal below. It follows the target
configuration work ([targets.md](targets.md)), which moved board and chip
knowledge into `targets/`. Today an application still needs a lot of
build code of its own, and the repository's examples are built differently
from a user's application.

## Contents

- [Goals](#goals)
- [Today](#today)
- [The shape of an app](#the-shape-of-an-app)
- [The target section](#the-target-section)
- [Features from devices](#features-from-devices)
- [What DaveOS builds](#what-daveos-builds)
- [In-repository examples](#in-repository-examples)
- [Host applications](#host-applications)
- [Testing and CI](#testing-and-ci)
- [Migration](#migration)
- [Open questions](#open-questions)

## Goals

1. **An app is a description, its code, and a short `meson.build`.** The
   description (`app.io.yaml`) says which board it runs on and what is
   attached; the code is the application; `meson.build` lists the sources and
   hands both to DaveOS. Everything else (target resolution, IO generation,
   compiling against the board, images, programming targets, memory reports)
   is DaveOS's Meson.
2. **Users depend on DaveOS.** An application repository consumes DaveOS as a
   Meson subproject, pinned to a commit by a wrap file.
3. **Examples look like user apps.** Each example in the repository is a
   directory with the same three parts, built the way a user builds theirs.
   The difference is only how DaveOS arrives: a symlink instead of a wrap.
4. **Generated code where possible.** Apps use the IO checker's `gen::Io` for
   consoles, buses, devices and signals, rather than constructing drivers by
   hand.
5. **One shape for host and STM32 apps.**

Non-goals: changing the scheduler, module or IO APIs; supporting build
systems other than Meson.

## Today

| | STM32 starters (`starters/stm32*`) | Full example (`examples/stm32_console`) | Host examples and starter |
| --- | --- | --- | --- |
| Built by | its own project, DaveOS as a subproject | DaveOS's top-level build | DaveOS's build / own project |
| Board and features | `meson.options` and a fixed list in `meson.build` | DaveOS options | none |
| IO description | none: drivers built by hand | `app.io.yaml`, checked and generated | none |
| Build logic in the app | dependency fallbacks, objcopy, flash targets (~40 lines) | ~300 lines, including the generated composition | small |

Meson has no user-defined functions, so whichever project calls
`executable()` must contain the firmware logic. That is why the starters
repeat it, and why the only way to share it is for **DaveOS to build the
app**: the app tells DaveOS where its files are.

## The shape of an app

A user's repository:

```text
my-app/
  app.io.yaml               # target and hardware
  appmain.cpp               # application code (any number of sources)
  meson.build               # lists the sources, hands them to DaveOS
  subprojects/daveos.wrap   # pins DaveOS to a commit
```

Its `meson.build` is fixed boilerplate apart from the name and source list:

```meson
project('my-app', ['c', 'cpp'], meson_version: '>=1.3')
meson.override_dependency('daveos-app', declare_dependency(
  sources: files('appmain.cpp'), include_directories: include_directories('.')))
daveos = subproject('daveos', default_options: [
  'app_name=my-app',
  'app_description=' + meson.current_source_dir() / 'app.io.yaml',
])
foreach name, command : daveos.get_variable('programming_commands')
  run_target(name, command: command)   # flash, flash-openocd, flash-plan
endforeach
```

Meson's sandbox keeps a subproject from naming the app's files, so the
sources travel as the `daveos-app` dependency (compiled inside DaveOS's
firmware target) and the description's path as an option value.

Why a subproject: it is Meson's only way for one project to run another's
build files. The app stays an ordinary Meson project, so it keeps full control
of its own configuration: other libraries, other subprojects or system
packages, generated files, its own tests and targets. DaveOS only owns the
firmware recipe.

The app hands DaveOS anything it built or found through
`meson.override_dependency()`, which is global across a build: it registers
each under a name before calling `subproject('daveos', …)` and lists the names
in `app_dependencies`; DaveOS calls `dependency(name)` for each and links it
into the firmware.

```meson
project('my-app', ['c', 'cpp'], meson_version: '>=1.3')
here = meson.current_source_dir()
protocol = static_library('protocol', 'protocol/codec.cpp')
meson.override_dependency('my-app-protocol',
  declare_dependency(link_with: protocol, include_directories: 'protocol'))
meson.override_dependency('daveos-app', declare_dependency(sources: files('appmain.cpp')))
daveos = subproject('daveos', default_options: [
  'app_name=my-app',
  'app_description=' + here / 'app.io.yaml',
  'app_dependencies=my-app-protocol',
])
test('codec', executable('codec-test', 'protocol/codec_test.cpp',
  dependencies: dependency('my-app-protocol')))
```

Generated headers and sources travel the same way, as a
`declare_dependency(sources: …)`. The alternative, the app calling
`executable()` itself with a DaveOS dependency, gives more control but makes
every app repeat the post-link steps (images, programming targets, memory
report), which is what the starters do today.

Configure and build (as built in the prototype; see below):

```sh
meson subprojects download           # first time, for a wrap
python3 subprojects/daveos/tools/app.py setup build [--board BOARD]
meson compile -C build
meson compile -C build flash-plan    # or flash, flash-openocd
```

`--board` overrides the description's board for trying another one without
editing the file.

## The target section

`app.io.yaml` gains one top-level section, read by `tools/target.py` before
the IO checker runs:

```yaml
schema: daveos-io/1
target:
  board: nucleo-h533re      # platform/stm32/boards/; or `platform: host`
  fixture: bench-h533       # optional: targets/fixtures/
  features: [health]        # only features no device implies
  bootloader: false         # optional; A/B boards may say true
include: [$board]           # the board's board.io.yaml (shorthand, see below)
devices:
  console: {compatible: daveos/console, port0: vcp, port1: usb}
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
  `daveos/lwip-tcp` needs `net` and `tcp`).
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

## What DaveOS builds

When `app_description` is set, DaveOS's top-level `meson.build`:

1. Reads `target:` (`tools/target.py meson --app <description>`), resolves
   board, fixture and features, and configures the platform as today.
2. Runs the IO checker on the description and generates `io.hpp`.
3. Links the dependencies the resolved features need: today's `components`
   table in `examples/stm32_console/meson.build` moves into DaveOS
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
  subprojects/daveos -> ../../..     # committed symlink, instead of a wrap
```

It is built exactly as a user's app is:

```sh
meson setup build/blinky examples/blinky --cross-file meson/stm32.ini
meson compile -C build/blinky
```

DaveOS's own top-level build no longer builds examples; it builds the
libraries, platforms, tools and tests. A small script (or a Meson
`run_target` in DaveOS) can configure and build every example for CI and for
developers.

The symlink makes a loop (`examples/blinky/subprojects/daveos` is the
repository root). Meson does not follow it unless asked, `find` and `grep -r`
do not follow symlinks, and `tools/check.py`'s file walk must skip
`subprojects/`.

The starters disappear as a separate concept: an example *is* a starter. Copy
its directory, replace the symlink with a wrap, and it is a new project.

## Host applications

The same shape, with `target: {platform: host}` (or `fake`). A description may
then have no devices. App tests need no DaveOS option: the app's own
`meson.build` defines them after calling DaveOS, against the dependencies
DaveOS exports (`daveos-fake`, `daveos-core`), as `examples/counter` does.

## Testing and CI

- CI builds each example as its own project, as the starter tests do today,
  with and without the pinned wrap (the `--starter-pinned` lane becomes an
  example lane).
- HIL configurations name the example's build directory; the harness finds
  images through `build-config.json` instead of
  `build/…/examples/stm32_console/…` paths (`tests/hil/conftest.py`,
  `board.py`, `build_config.py`, `tools/verify_version.py`).
- DaveOS's own build keeps its unit tests, ARM compile checks and bootloader
  builds. The bootloader stays a DaveOS executable that app builds include
  when `bootloader: true`.

## Migration

Each step leaves everything building; the old path is removed last.

1. **Machinery.** `target:` in the IO schema; `target.py --app`; feature
   derivation (with tests); DaveOS options `app_name`, `app_description`,
   `app_dependencies` (sources arrive as the `daveos-app` dependency); the app build path, at
   first beside the existing example build. A test app that links an
   app-built library through `app_dependencies` proves that channel.
2. **A minimal STM32 example** (`examples/blinky`: UART console, LED signal,
   board commands) on every board, built in CI. Replaces `starters/stm32`.
   Done: its README carries the starter's user guidance (boards, vendor
   submodules, starting your own project from a copy).
3. **Host examples and the application starter** in the same shape,
   replacing `examples/hello`, `examples/console`, `examples/system` and
   `starters/application`. Done: the three are apps, `examples/counter`
   replaced the application starter (its test is the app's own), DaveOS's
   tests still compile their sources as smoke tests (`tests/examples`), and
   `tests/apps` builds and runs each as a standalone project.
4. **The storage starter** as an example using generated IO for its SD card.
   Done as `examples/storage`: its console comes from generated IO; the SD
   card keeps its library module (`card.hpp`), since there is no SD binding
   yet, so `sd` and `fatfs` are listed in `target.features`. With it,
   `starters/` and the starter test lane are removed (nothing is pinned in
   this repository any more).
5. **The full console example**, the largest and most tested: move its
   component table into DaveOS, build it as an app, repoint HIL and CI, and
   run the full H563, H755 and small-board HIL suites. Done, with these
   decisions:
   - The table's *library* column moved into DaveOS (`apps/app/meson.build`
     maps each feature to the libraries it needs); the *composition* (module
     members, interrupt-route sources) stayed in the example's own
     `meson.build`, since it is the app's.
   - To compose itself, the example reads the target `tools/app.py`
     resolved: the script writes `BUILD/daveos-target.ini`, machine-file
     properties (`daveos_features`, `daveos_fixture_has`,
     `daveos_bootloader`...) layered as a cross (or native) file, which Meson
     re-reads on reconfigure. A `fs.read()` of the build directory is not
     allowed.
   - `target.derive_features: false` turns off feature derivation for a
     description that picks nodes with `when:` (the example's console names
     every port). `--features` (and `-Ddaveos:features`) replace the
     description's list; `default` stands for the board's set.
   - `tools/app.py --profile NAME` takes features and the bootloader from
     `meson/profiles/NAME.ini`.
   - App builds support the bootloader: slot B, the update package and the
     factory image (with the H755's M4). The explicit `otp_programming`
     option reaches app code as `DAVEOS_OTP_PROGRAMMING`.
   - DaveOS's own build no longer builds examples. The HIL harness, the
     version check and CI use the app layout (`subprojects/daveos/apps/app`).
6. **Remove** the old example build in DaveOS's top-level `meson.build`, the
   `starters/` directory and its tests, and update the docs and guides. Done:
   the example build and `starters/` went with steps 4 and 5; the `examples`
   option, which by then only meant "build Nucleo board support", is gone, and
   `stm32_support` carries that meaning. Programming
   targets exist whenever the build made firmware.

## What the prototype changed

- **Sources travel as a dependency.** Meson's sandbox stops a subproject from
  naming the app's files (`files()`, a target's `input:`), so `app_sources`
  is gone: the app registers its sources and include directory as the
  dependency `daveos-app` with `meson.override_dependency()`, and DaveOS links
  it. The description is passed to the IO checker as a path on its command
  line, which the sandbox allows; the checker's depfile tracks it.
- **No board include in the app's description.** DaveOS adds the board's
  `board.io.yaml` and the fixture's IO file with the checker's `--include`, so
  the `$board` shorthand is unnecessary.
- **Defaults for boilerplate headers.** DaveOS provides `appmain.h` (the
  board's `main.c` includes it) and `platform/stm32/app_types.hpp` (`app::Event`
  and `app::Platform` for generated code); an app overrides either by having
  its own.
- **A toolchain-only cross file.** `meson/stm32.ini` sets DaveOS options,
  which an app's top-level project does not have; apps use
  `meson/arm-none-eabi.ini`.
- **Programming targets.** Meson does not resolve an `alias_target` to a run
  target inside a subproject. In an app build DaveOS exports
  `programming_commands` and the app defines `flash`, `flash-openocd` and
  `flash-plan` with a three-line loop.
- **The `board` option defaults to empty**, meaning the description's board
  (or `nucleo-h563zi` for DaveOS's own builds), so `-Ddaveos:board=` can
  override an app.
- **A setup script gives every project the board's CPU flags.** DaveOS's
  `add_project_arguments` reaches only DaveOS, so a library the app builds
  (or another subproject it uses) was compiled for the wrong core and failed
  to link (`uses VFP register arguments`). `tools/app.py setup BUILD --app DIR
  [--board B]` reads `target:`, writes `BUILD/daveos-board.ini` (the core's
  flags as global `c_args`/`cpp_args`/link arguments, and the board's name as
  a property) and runs `meson setup` with `meson/arm-none-eabi.ini` and that
  file. DaveOS fails the configure if the file's board differs from the one
  it resolves, and warns when an app build has no board file. Meson keeps the
  flags a build was first configured with, so a board change deletes the
  build directory and configures it afresh. An app that links its own static
  library through `app_dependencies` builds and links this way.

## Open questions

1. **Programming targets from a subproject.** `run_target`s defined inside
   DaveOS live in the subproject; check in step 1 how they are invoked from
   the app's build directory (`meson compile -C build flash` versus a
   subproject-qualified name), and whether the app needs a one-line
   re-export.
2. **Cross file before download.** With a wrap, `subprojects/daveos/meson/stm32.ini`
   exists only after `meson subprojects download`. The alternatives are
   documenting that step (above) or keeping a copy of the cross file in each
   app.
3. **Artifact location.** Images built by the subproject land under
   `build/subprojects/daveos/…`. Recording paths in `build-config.json`
   covers tools and tests; people may still want them at the top of the
   build directory.
4. **Composition.** Whether the full example keeps a generated module list
   (an opt-in DaveOS option) or moves to an explicit `appmain.cpp` with a
   few `#if`s for its feature combinations.
5. **Feature names on bindings.** Whether bindings name their feature
   directly, or `targets/features.yaml` maps `compatible` strings to
   features, keeping feature knowledge in one file.
