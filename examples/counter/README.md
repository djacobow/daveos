# Counter: a host app with a fake-time test

One module (`counter.hpp`) with a 1 ms periodic task. `main.cpp` runs it on
the real-time host platform; `counter_test.cpp` tests the same module on the
fake-time platform. It is laid out like your own application
([applications spec](../../docs/spec/apps.md)):

| File | What it is |
| --- | --- |
| `app.io.yaml` | The description: `target: {platform: host}`, no board and no devices. |
| `counter.hpp`, `main.cpp` | The application: the module, and a `main()` that runs it. |
| `counter_test.cpp` | A fake-time test of the module. |
| `meson.build` | Registers `main.cpp` as `tasuki-app` and hands it to Tasuki, which builds the program; defines the test itself, against Tasuki's `tasuki-fake`. |
| `subprojects/tasuki` | Tasuki. Here, a symlink to this repository; in your project, a wrap. |

Module constructors are passive; the scheduler runs stage1 for every module
before any stage2 callback. The Counter declares its 1 ms repeat with
`TASUKI_PERIODIC`, and `make_application` owns the scheduler and handles
initialization. Add a borrowed logger, CommandSourceList, or both as factory
arguments when needed.

## Build it here

From the repository root, with Meson, Ninja, Python 3 and a C++20 compiler:

```sh
python3 tools/app.py setup build/counter --app examples/counter
meson compile -C build/counter
meson test -C build/counter
./build/counter/counter
```

The test is the app's own: `meson.build` defines it after Tasuki, as an
ordinary Meson test. That is the general rule: your `meson.build` stays an
ordinary Meson project (your libraries, other subprojects, your tests), and
Tasuki builds the program from what you hand it.

## Start your own project from it

From the Tasuki checkout, create a project named `my-counter` alongside it:

```sh
python3 tools/app.py new ../my-counter
cd ../my-counter
python3 subprojects/tasuki/tools/app.py setup build
meson compile -C build
./build/my-counter
meson test -C build --print-errorlogs
```

The program prints `Three ticks completed`. The test runs the same Counter
with a fake clock that advances to each due task. Open `counter.hpp` and
change `milliseconds{1}` to `milliseconds{5}`. When should the third tick
finish? Run `meson test -C build` again. It rebuilds the test and fails its
original expectation of 3,000 microseconds. In `counter_test.cpp`, change
`platform.now() == 3000` to `platform.now() == 15000` and rerun the test.
The callbacks ran at 5, 10, and 15 ms of simulated time.

Keep device access behind injected interfaces so the same module can later run
on an STM32 board; [blinky](../blinky/README.md) shows the board version of
this layout.
