# A small DaveOS application

Copy this directory into a new repository and run the commands below from that
repository's root. It contains one module, a real-time host executable, and a
fake-time test of the same module. Application module constructors are passive;
the scheduler runs stage1 for every module before any stage2 callback.

```sh
meson setup build/host
meson compile -C build/host
meson test -C build/host --print-errorlogs
./build/host/my-app
```

The first setup downloads DaveOS through `subprojects/daveos.wrap`. Its revision
pins a tested DaveOS commit; keep future upgrades pinned to commits (see
[Updating the dependency pin](#updating-the-dependency-pin)).
For local development, place a checkout (or symlink) at `subprojects/daveos`
before setup to skip the download. The real-time host platform starts its
timer thread when constructed in `main()`; module initialization waits for `run()`.
These commands need Meson, Ninja, and a C++20 compiler, but do not download
DaveOS's own test dependencies.

The Counter declares its 1 ms repeat with `DAVEOS_PERIODIC`; no init override is
needed. `make_application` owns the scheduler and handles initialization. The
starter has no logging or commands. Add a borrowed logger, CommandSourceList,
or both as factory arguments when needed. Sources bind automatically after both
initialization stages; no separate dispatcher/connect call is needed.

To grow the application, add modules to `ModuleList` and test them on the fake
platform. Keep device access behind injected interfaces so the same module can
later run on an STM32 platform. The repository's STM32 console demonstrates
board startup, linker configuration, peripherals, and optional console ports;
this starter intentionally supplies only host/fake build targets.

## Updating the dependency pin

For a release, commit the framework changes first, then set `revision` in every starter `subprojects/daveos.wrap` file to that
full commit hash (`git rev-parse HEAD`). Commit the pin updates separately and
publish both commits. Rebuild the starters against the selected revision; keep
pins fixed to commits rather than moving branches.

The repository tests both the current checkout and the exact wrap revision.
Use the `--starter-pinned` test lane described in
[testing](../../docs/testing.md#starter-dependency-checks) when updating the pin;
a passing HEAD-consumer build alone does not validate a published starter.
