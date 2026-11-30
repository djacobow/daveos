# Logging and commands on your computer

Run the [host console](../../examples/console/console.cpp) from the Tasuki
checkout:

```sh
python3 tools/app.py setup build/console --app examples/console
meson compile -C build/console
./build/console/console
```

At its prompt, enter `help`, then `console echo "hello world"`. The echo
handler receives one argument and logs `hello world`. Type `console exit`
to return to your shell.

## Add a command

In `examples/console/console.cpp`, add this member to `app::Console`:

```cpp
core::Status Greet(std::string_view name) {
  I_("Hello, {}!", name);
  return core::Status::ok;
}
```

Add its descriptor to the existing array in `commands()`, beside `Echo`
and `Exit`:

```cpp
TASUKI_COMMAND(Console, Greet, "greet", "Greet someone", core::arg("name"))
```

Rebuild with `meson compile -C build/console` and run the program again.
Enter `console greet "Ada Lovelace"`. The log should contain
`Hello, Ada Lovelace!`. Try `console greet` alone to see the dispatcher's
[argument check](../../PROJECT.md#core-026). Type `console exit` when finished.

## How a line reaches your module

In `main()`, the terminal supplies a **command source** to the Application
and a **subscriber** to the logger. The source dispatches each complete
line to the named module and handler. The handler's `I_(...)` queues a log
record; the subscriber sends it to the terminal when the scheduler has time.
This app uses stdin and stdout. The board console uses the same line handler
over a serial port.

See the [command guide](../guides/core-api.md#commands) for argument types,
bounds, and choices. To try the console on hardware, [build Blinky](03-hardware-console.md).
