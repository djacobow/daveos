# Your own board

How to build for a board that lives in your project instead of in Tasuki.
The rules are in [an app's own board](../spec/apps.md#an-apps-own-board) and
the [board description](../spec/targets.md#boards);
[tasuki-app](https://github.com/djacobow/tasuki-app) is a complete product
laid out this way, on an STM32H533RE with a display, an SD card and A/B
updates.

## Start from the closest Tasuki board

A board directory needs a chip Tasuki describes (`python3 tools/target.py
list`). Copy the Tasuki board with that chip, or the closest one, into your
project, and rename it:

```sh
cp -a subprojects/tasuki/platform/stm32/boards/nucleo-h533re boards/acme-h533
mv boards/acme-h533/nucleo-h533re.ioc boards/acme-h533/acme-h533.ioc
```

Then, in the copy:

1. Set `board:` in `board.yaml` to the directory's name; it must not be a
   Tasuki board's name. Change `project name` in `cubemx.txt` to match.
2. In `Core/Src/system_stm32h5xx.c`, replace
   `SCB->VTOR = FLASH_BASE | VECT_TAB_OFFSET;` with
   `{ extern void tasuki_set_vector_table(void); tasuki_set_vector_table(); }`.
   Tasuki patches this line in its own boards so that A/B images run from
   either slot; it cannot patch yours.
3. Describe your hardware: LEDs, button and console ports in `board.yaml`;
   buses and on-board parts in `board.io.yaml`. A part on the board (not
   `optional`) turns on its feature for every app on the board.
4. For A/B updates, replace `bootloader: false` with a policy, and give your
   product its own ID:

   ```yaml
   bootloader:
     reservation: 32 KiB
     product: 0xac53
   ```

If your pins differ from the Nucleo's, the board code changes with them:
regenerate CubeMX's code from `cubemx.txt`
(`python3 subprojects/tasuki/tools/cubemx.py configure boards/acme-h533`,
then `generate`), and give a bus whose pins Tasuki's shared traits do not
cover its own traits header, named in `board.io.yaml`'s `headers:`
(tasuki-app's `acme_spi1.hpp` puts SPI1 on PB3/PB4/PB5).

Blinky uses the Nucleo board's [optional console startup helper](../spec/apps.md#optional-board-console-startup).
Keep it if the new board uses the same timer and console setup. A board
with its own startup can provide its own helper, or let the app assemble
its modules and call `Application::run()` directly.

## Point the app at it

In `app.io.yaml`, name the board by its path:

```yaml
target: {board: boards/acme-h533}
```

and keep the board block in `meson.build` before `subproject('tasuki')`, as
every Tasuki example has it ([the shape of an app](../spec/apps.md#the-shape-of-an-app)).
The block hands the board's code to Tasuki; without it the configure stops
and says so. Then set up and build as usual:

```sh
python3 subprojects/tasuki/tools/app.py setup build
meson compile -C build
```

`--board boards/other` builds for another board directory without editing
the description.

## What is not supported yet

- A chip Tasuki does not describe.
- A dual-core board (the H755's sleeping M4 needs board Meson code that
  Tasuki would run).
- A board directory outside the app's source tree, such as a board shared by
  several products as its own subproject.
