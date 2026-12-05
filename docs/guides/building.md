# Building and checking Tasuki

How to build and check Tasuki itself: its libraries, tests, formatting, lint,
the ARM compile check and the sanitizers. An application, including any
firmware for a board, is built as an app with `tools/app.py`
([applications](../spec/apps.md)); see [Boards](boards.md) for each board and
[Features and fixtures](features.md) for choosing what a build contains.

Run these commands from the Tasuki repository root.

## Build and run

Install Meson (1.3 or newer), Ninja, clang++, Python 3, clang-format 15, and
cppcheck 2.19.0. CI builds this pinned version from a checksum-verified upstream
archive under `build/ci-tools/`; Ubuntu 24.04’s packaged 2.13 cannot expand
the C++20 `__VA_OPT__` used by our enum macros. The first test-enabled setup
downloads Catch2 3.16.0 and verifies its SHA-256. It is a test-only dependency. Python helpers use only the standard library;
the Python tests need pytest (`requirements-test.txt`; see [Testing](testing.md)).

```sh
meson setup build/host --native-file meson/clang.ini
meson compile -C build/host
meson test -C build/host --print-errorlogs
```

The host configuration also builds fake-time tests, and compiles the host
examples' sources as smoke tests on both platforms (`tests/examples`). To build
only the fake adapter:

```sh
meson setup build/fake --native-file meson/clang.ini -Dplatform=fake
meson compile -C build/fake
meson test -C build/fake --print-errorlogs
```

The examples themselves are apps with their own Meson projects
([applications spec](../spec/apps.md)): `python3 tools/app.py setup build/system --app
examples/system`, `meson compile -C build/system`, then run
`build/system/system`.

`-Dtests=false` omits Catch2 and unit/integration test executables.
Meson suites are `smoke`, `unit`, and
`integration`; use `meson test -C build/host --suite unit` to select one.

All generated files, downloaded test sources, and analysis caches live under the
ignored `build/` directory. It can be removed entirely and regenerated. Installed
toolchains in `tools/external/` are separately ignored inputs, not build outputs.

## Formatting and linting

```sh
meson compile -C build/host format       # Rewrite project C++ using Google style.
meson compile -C build/host format-check # Check without editing.
meson compile -C build/host lint         # cppcheck; diagnostics fail the target.
```

These targets are available in every configuration. They also work without Meson:
`python3 tools/check.py format-check` and `python3 tools/check.py lint`.
Formatting uses Google style with blank lines between function and class
definitions (`SeparateDefinitionBlocks: Always`), including inline methods.
Namespace contents are indented (`NamespaceIndentation: All`). Control-flow
bodies require braces (`InsertBraces: true`); clang-format applies this to
`if`/`else` and loops, including single-statement bodies.
Use short namespace aliases (for example, `namespace core = tasuki::core;`)
and qualified names instead of namespace-wide using directives.
The helper prefers `clang-format-15`, falling back to `clang-format`. Lint checks
production code and examples, including both platform
configurations. The `duplInheritedMember` diagnostic is suppressed because CRTP intentionally hides
inherited defaults; other enabled warning, performance, and portability checks
remain active. Test and downloaded framework sources are excluded from cppcheck.
CubeMX-generated `Core/` files and copied `Drivers/` are excluded from both
formatting and linting; regeneration preserves ST's formatting.

## ARM compile check

STM32CubeH5 is pinned as a Git submodule at
`third_party/STM32CubeH5`. Initialize its HAL and CMSIS device dependencies
after cloning Tasuki:

```sh
git submodule update --init third_party/STM32CubeH5
git -C third_party/STM32CubeH5 submodule update --init --recursive \
  Drivers/CMSIS/Device/ST/STM32H5xx Drivers/STM32H5xx_HAL_Driver
```

These commands omit the board BSP and middleware submodules. Each board's code
uses CubeMX-generated configuration with these external HAL/CMSIS sources. Vendor sources live outside the project formatting
and linting paths.

Put `arm-none-eabi-g++`, `arm-none-eabi-ar`, and the companion tools on `PATH`.
For the locally installed toolchain:

```sh
export PATH="$PWD/tools/external/arm-gnu-toolchain-15.2.rel1-x86_64-arm-none-eabi/bin:$PATH"
meson setup build/arm --cross-file meson/stm32.ini
meson compile -C build/arm
```

This builds a Cortex-M33 static archive that instantiates the scheduler, queue,
command dispatcher, and optional logger APIs without host dependencies. The
STM32 adapter library is also built; `-Dstm32_support=true` adds Nucleo board
support (and is needed for `-Dbootloader=true`).
Neither static library is a firmware image.
The shared `meson/stm32.ini` cross file selects the ARM toolchain and
`platform=stm32`. Meson selects CPU and hard-float flags from `board`, which
takes ST's Nucleo board names: `nucleo-h563zi` (the default, Cortex-M33/FPv5
single precision), `nucleo-h503rb` and `nucleo-h533re` (the same core),
`nucleo-h755zi-q` (Cortex-M7/FPv5 double precision) or `nucleo-g0b1re`
(Cortex-M0+, soft float; its status is in
[STM32-003-14](../spec/stm32.md#stm32-003-14)). `python3 tools/target.py
list` shows them. The H755 sleeping M4 has its own Cortex-M4/FPv4 flags.
Board selection applies to the platform libraries as well as the application.

## Sanitizers and CI

```sh
meson setup build/asan --native-file meson/clang.ini -Db_sanitize=address,undefined -Db_lundef=false
meson compile -C build/asan -j 4
meson test -C build/asan --print-errorlogs

meson setup build/tsan --native-file meson/clang.ini -Db_sanitize=thread -Db_lundef=false
meson compile -C build/tsan -j 4
meson test -C build/tsan --print-errorlogs
```

GitHub Actions runs host/fake tests, a host build with logging disabled, sanitizers,
format/lint checks, and the ARM core, H563 console, and H755 M7/M4 firmware builds.
It also builds the example apps as standalone projects, invalid API uses at compile
time, board switching, and independent STM32 console-port/logging configurations. Allocation tests
instrument C++ `new` during representative core operations in ordinary and ASan builds (TSan owns its own allocator interceptors);
they do not certify allocator behavior inside every platform libc
formatting implementation. ARM firmware must validate its chosen libc as well.

Remaining work is tracked in [TODO.md](../../TODO.md).

## Repository layout

Code is organized by component, with headers and implementations together:
`lib/core/{foundation,schedule,command,event,logging,queue,platform,enum,state_machine}/` and
`platform/{host,fake,stm32h5,stm32h7,detail}/`. Optional networking lives in
`lib/net/` and console helpers in `lib/console/`, with shared hardware support in `platform/stm32/ethernet/`.
Executable bootloaders live in `apps/bootloader/` (`stm32h5/` for every H5
board with an A/B layout, `nucleo-h755zi-q/` for the dual-core H755); their portable
policy and journal library lives in `lib/boot/`. Vendor submodules live under
`third_party/`, with configuration and adapters kept in their owning components.
There is no separate `include/` or `src/` tree. Library include paths start at
`lib/`, for example `#include "core/schedule/scheduler.hpp"`; platform includes
start at the repository root. Meson supplies these include roots. Namespaces follow
the components: `tasuki::core`, `tasuki::platform::*`, `tasuki::console`,
`tasuki::io`, `tasuki::hal`, `tasuki::drivers`, `tasuki::net` (including
`tasuki::net::stm32`), and likewise for the other `lib/` components.

Headers defining templates use `.hpp`; other headers use `.h`. C++ translation
units use `.cpp`. Generated and third-party files retain their supplied names.
The shared STM32 template declarations and CMSIS-dependent definitions live
side by side in `platform/stm32/detail/tim2.hpp` and `tim2_impl.hpp`.

Build definitions follow the dependency and target directories:

- `lib/meson.build`: reusable libraries, each with its own component build file.
- `lib/core/meson.build`: allocation-free core headers.
- `apps/bootloader/{stm32h5,nucleo-h755zi-q}/meson.build`: bootloader executables and A/B layouts.
- `platform/{host,fake,stm32h5,stm32h7}/meson.build`: reusable adapter libraries.
- `platform/{stm32h5,stm32h7}/{cmsis,hal}/meson.build`: vendor headers, device flags,
  and HAL component source dependencies.
- `apps/app/meson.build`: the firmware recipe every app build shares
  ([applications](../spec/apps.md)). The examples under `examples/` are apps
  with their own Meson projects, not part of this build.
- `tests/catch2/meson.build`: test framework dependency; other test directories
  define their respective test executables.
- `tools/meson.build`: formatting and lint targets.

The root `meson.build` selects the platform and includes these groups. HAL sources
compile separately for each firmware target, using that target's
`stm32h5xx_hal_conf.h` or `stm32h7xx_hal_conf.h`. Host/fake configurations do not require ST submodules;
STM32 configurations require CMSIS even when examples are disabled.

Test binaries live in their corresponding directories under `build/`.
Use `meson test -C build/host` to run tests without depending on binary paths.
Bootloader artifacts live under `build/<configuration>/apps/bootloader/<stm32h5 or board>/`,
and generated version stamps under `build/<configuration>/lib/util/`.
After updating an existing checkout, initialize dependencies using the
`third_party/` paths in [the ARM compile check](#arm-compile-check) and
[Boards](boards.md), and regenerate build directories to refresh
source paths and compilation databases. A configuration that still contains
removed Meson options must be recreated with the current options.
