# Tasuki

A C++20 cooperative scheduler for embedded applications, with fixed storage,
run-to-completion callbacks, and optional logging, commands, and networking.
Host and fake-time platforms support development without hardware. The Nucleo
H563 and H755 ports share reusable UART, USB CDC, and TCP console components,
an A/B bootloader and firmware updates. Smaller NUCLEO-H503RB and
NUCLEO-H533RE ports run the UART and USB consoles and an SSD1306 display, and
a NUCLEO-G0B1RE (Cortex-M0+) builds the UART console. Boards, chips and test
benches are described in `targets/`; `python3 tools/target.py list` shows what
each board offers.

*The name:* a tasuki (襷) is the cloth sash the runners of an ekiden, a
Japanese long-distance relay, hand to each other at every exchange. Tasuki's
tasks work the same way: each runs its leg and hands control on, cleanly and
on time, so the whole team gets there. (The project was called DaveOS until
November 2026.)

## Learn in five steps

Each step builds on the same objects: module, platform, Application, subscriber,
and command source. Stop at the level your application needs.

1. [Hello and a periodic task](docs/tutorial/01-hello.md): one module, a platform, and Application.
2. [Logging and commands](docs/tutorial/02-logging-and-commands.md): add subscribers and command sources independently.
3. [A hardware console](docs/tutorial/03-hardware-console.md): an app on a Nucleo board, starting from blinky.
4. [Custom components](docs/tutorial/04-custom-components.md): add your own console port, board, or application wiring.
5. [IO descriptions](docs/tutorial/05-io.md): describe buses and chips, and let the build check and wire them.

## Build and try

Install Meson, Ninja, a C++20 compiler, Python 3, and uv, then run from this directory:

```sh
export UV_CACHE_DIR="$PWD/build/uv-cache"
uv venv build/venv
source build/venv/bin/activate
uv pip install meson ninja -r requirements-test.txt
meson setup build/host --native-file meson/clang.ini
meson compile -C build/host
meson test -C build/host --print-errorlogs
```

That builds and tests Tasuki itself. Each example under `examples/` is an app
with its own Meson project, laid out like yours would be
([applications spec](docs/spec/apps.md)); build and run one with:

```sh
python3 tools/app.py setup build/console --app examples/console
meson compile -C build/console
./build/console/console
```

The console accepts `help`, `console echo "hello world"`, and `console exit`.
Build outputs stay under the ignored `build/` directory.

## Repository layout

- `lib/`: reusable libraries, with headers and implementations together by component.
- `platform/`: host, fake-time and STM32 adapters, including board support.
- `apps/bootloader/`: H563 and H755 bootloader executables.
- `targets/`: family, chip and test-fixture descriptions that the build and IO
  checker read ([targets spec](docs/spec/targets.md)). A board's description
  lives in its board directory, `platform/stm32/boards/<board>/` (`board.yaml`,
  `board.io.yaml`, the CubeMX script `cubemx.txt` and the board code).
- `third_party/`: pinned vendor submodules; integration code stays in `lib/` or `platform/`.
- `examples/`: apps, each laid out as a project of your own would be (copy one
  to start), plus the full STM32 console example.
- `tests/`, `docs/`, `meson/` and `tools/`: validation, documentation, build
  configuration and tooling.

Library includes are relative to `lib/` (for example,
`#include "core/schedule/application.hpp"`); platform includes are relative to
the repository root. Meson dependencies supply both include roots.

## Documentation

[The documentation map](docs/README.md) lists everything, by kind:

- **Tutorials** ([docs/tutorial/](docs/tutorial/)): the five steps above.
- **Guides** ([docs/guides/](docs/guides/)): how to do one thing, such as
  [writing an app](docs/guides/applications.md), choosing
  [features and fixtures](docs/guides/features.md), building for and
  [programming](docs/guides/programming.md) a [board](docs/guides/boards.md),
  and [testing](docs/guides/testing.md), on the host and on hardware.
- **Specifications** ([docs/spec/](docs/spec/README.md)): what Tasuki does,
  the contracts the guides rely on. The concept and core are in
  [PROJECT.md](PROJECT.md).
- **Examples:** [counter](examples/counter/README.md), a host app with its own
  fake-time test; [blinky](examples/blinky/README.md), the smallest STM32 app,
  laid out like your own project; [storage](examples/storage/README.md), an SD
  card and FAT commands built only from the libraries (H563 and H755).

Outstanding work and hardware validation are in [TODO.md](TODO.md). Working on
Tasuki itself? The map also lists the design documents.

STM32 apps reuse our CubeMX-generated startup and peripheral support,
not ST's board BSP. HAL, USB middleware, and lwIP remain pinned submodules.
