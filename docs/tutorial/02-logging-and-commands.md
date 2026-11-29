# 2. Logging and commands

Like step 1, this runs on your computer. Keep the same module/platform/Application structure. Add a subscriber to receive
log records, and a command source to submit complete input lines. Logging and
commands are independent: either, both, or neither can be present.

For host output, use the standard sink rather than writing a printf callback:

```cpp
#include "core/logging/logger.hpp"
#include "platform/host/io.hpp"

auto logger = core::make_logger(platform, core::SubscriberList{
    tasuki::platform::host::stdout_subscriber()});
auto app = core::make_application<Event>(platform, modules, logger);
```

A module logs with `I_("started")`, `W_(...)`, or the other severity macros.
Records capture the timestamp and caller context immediately; subscribers receive
them in scheduler idle time. The host sink prints the standard time/severity/name
prefix, appends a newline, and flushes stdout. Do not add a newline to log formats.
Warnings, errors and fatal records also carry the file and line of the call,
shown after the message: `... W greeter.Hello         : low battery (greeter.cpp:31)`.

Declare commands on the module that implements them:

```cpp
static constexpr auto commands() {
  return std::array{TASUKI_COMMAND(Greeter, Hello, "hello", "Print a greeting")};
}

core::Status Hello() {
  I_("Hello!");
  return core::Status::ok;
}
```

If the module name is `greeter`, the command is `greeter hello`. The dispatcher
handles tokenization, quoting, abbreviated names, and the complete `help` tree.
A zero-parameter handler rejects extra arguments automatically. For typed input:

```cpp
core::Status Sample(float rate, std::optional<std::uint32_t> count) {
  return StartSampling(rate, count.value_or(100));
}

// In commands():
TASUKI_COMMAND(Sampler, Sample, "sample", "Collect samples",
               core::arg("rate").range(0.5f, 1000.0f),
               core::arg("count").min(1u))
```

The dispatcher checks count, conversion, and inclusive bounds before calling the
handler. Only trailing parameters may be optional. Booleans accept `true/false`;
`core::arg("enabled").friendly()` also accepts `1/0`, `on/off`, `yes/no`,
`enable/disable`, `high/low`, and `set/clear`, ignoring ASCII case. Unknown values
are errors. Integers accept decimal and explicit `0x`/`0b` prefixes; floats accept
finite decimal/scientific values. Metadata mismatches fail at compile time.

For unconverted text, use `std::string_view` with `core::arg("text")`.
For example, `Status Label(std::string_view text,
std::optional<std::string_view> suffix)` receives borrowed tokens after the normal
quote/escape processing. An omitted suffix is `std::nullopt`; `""` supplies an
empty string. Neither view should be retained after the handler returns.

Enum parameters can use named choices with the same lazy matching as command
names. Declare the enum at namespace scope:

```cpp
#define APP_ACTIONS(X) X(on) X(off) X(toggle)
TASUKI_ENUM(Action, std::uint8_t, APP_ACTIONS)
#undef APP_ACTIONS
```

Then declare a typed handler and its command inside the module:

```cpp
core::Status Led(std::uint8_t index, Action action);

// In commands():
TASUKI_COMMAND(Board, Led, "led", "Control a LED",
               core::arg("index").range(1u, 3u), core::arg("action"))
```

`on` matches exactly, `t` selects `toggle`, and `o` is ambiguous. Matching ignores
ASCII case. `std::optional<Action>` works too. Unknown and ambiguous choices
return `not_found` and `ambiguous_match` without calling the handler.

For different labels or a subset, provide a static constexpr table:

```cpp
inline constexpr std::array actions{
    core::EnumChoice{"enable", Action::on},
    core::EnumChoice{"disable", Action::off}};

// Argument declaration:
core::arg("action").choices<actions>()
```

Table enum types must match the handler; empty tables and duplicate/empty labels
fail compilation. Help displays available labels. An explicit table also works
with an ordinary `enum class` that was not declared through `TASUKI_ENUM`.

For unusual syntax, retain a `core::CommandArguments` handler and omit argument
metadata. It validates its own input. Raw argument views and typed
`std::string_view` parameters are borrowed only during the callback.

A console owns a `core::CommandSource`. Pass its source to Application:

```cpp
auto sources = core::CommandSourceList{terminal.command_source()};
auto app = core::make_application<Event>(platform, modules, logger, sources);
```

Application binds sources after both initialization stages. The console calls
`source.dispatch(line)` from a scheduled callback; interrupt/reader-thread code
must buffer incoming bytes first. Removing the logger argument keeps commands
active but makes log-based responses silent. `-Dlogging=false` removes logging
calls and their argument evaluation throughout the build.

Try the [interactive host console](../../examples/console/console.cpp):

```sh
python3 tools/app.py setup build/console --app examples/console
meson compile -C build/console
./build/console/console
```

Enter `help`, `console echo "hello world"`, then `console exit`.
The example runs the same console a board does (`console::Console`) over one
byte-stream port, stdin and stdout (`host::StdioStream`), and uses
`host::run(application)`. Simpler examples log with `host::stdout_subscriber()`.

Next: [a hardware console](03-hardware-console.md).

Typed handlers accept at most six parameters. Numeric bounds apply to integers
up to 32 bits and `float`; unbounded 64-bit integer and `double` parameters remain
supported. Optional parameters follow the same rules. The dispatcher's separate
token capacity includes module/command names and also limits raw handlers.

The default token buffer shrank from 16 to 8. Raw handlers therefore accept at
most six data arguments by default too. To retain a raw command with ten
arguments, use `make_application<core::Capacities{.arguments = 12}>(...)`
for a NoEvent application, or pass that capacity with the application's Event
type. This changes the token buffer, not the typed six-parameter limit.
