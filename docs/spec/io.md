# IO descriptions

Part of the [specifications](README.md), which lists them all and how they
relate to the design documents.

This specification states what is implemented. The rationale and the full
target design are in [the IO design](../design/io.md), and the remaining work
is in [the implementation plan](../design/io-plan.md). Phases 1 to 6 are
implemented. Descriptions are checked on every build. The STM32 console's
providers (I2C controllers, the MCU's lines, the MCP3425 and NCA9555), their
device tables and indexes, and its [signals](#signals) are generated from the
description.

## Contents

- [Files](#files)
- [YAML subset](#yaml-subset)
- [Values, units and expressions](#values-units-and-expressions)
- [Interfaces](#interfaces)
- [Bindings](#bindings)
- [Descriptions](#descriptions)
- [References](#references)
- [Checks](#checks)
- [Stable identities](#stable-identities)
- [Checker and outputs](#checker-and-outputs)
- [Generated code and runtime](#generated-code-and-runtime)
- [GPIO pins and the NCA9555](#gpio-pins-and-the-nca9555)
- [Bit-banged I2C](#bit-banged-i2c)
- [Byte streams](#byte-streams)
- [Signals](#signals)
- [Remote bus](#remote-bus)
- [Not yet implemented](#not-yet-implemented)

## Files

| File | Role |
| --- | --- |
| `lib/io/units.yaml` | Dimensions, quantity type names and every accepted unit |
| `lib/io/interfaces.yaml` | Interface kinds: multiplicity, attachment fields, capabilities, requirements |
| C++ headers beside each driver or platform backend | Bindings, embedded as YAML block comments, in the directories `lib/io/bindings.txt` lists |
| `targets/chips/*.yaml` | Chip descriptions ([targets](targets.md)); their `io`, `pins` and `peripherals` form each MCU binding |
| `*.io.yaml` | Descriptions and components |
| `lib/io/conversions.yaml` | Signal conversion and filter signatures (check 10) |
| `lib/io/schema/model.schema.json` | JSON Schema of `io.json` |
| `io.lock` | Stable node and signal IDs, committed beside the top-level description |
| `tools/io_check.py`, `tools/tasuki_io/` | The checker (Python standard library only) |
| `lib/io/units.hpp`, `convert.hpp`, `analog.hpp`, `signal.hpp` | C++ units, conversions, the analog channel handle and the signal store |
| `lib/io/stream.hpp`, `stream_bridge.hpp`, `lib/console/console.hpp` | Byte-stream ports, the bridge, and the console over them |
| `lib/net/datagram.h`, `lib/net/udp.h` | The datagram socket handle and its lwIP UDP provider |
| `lib/io/remote/` | Remote-bus wire format, server and client providers |
| `tools/tasuki_io/remote.py` | Python reference codec and host client for the remote bus |

Current bindings:
- `st/stm32-i2c` and `st/stm32-spi` in `platform/stm32/bus/driver.h`;
- `st/stm32h563zi`, `st/stm32h755zi` and `st/stm32h503rb` from the `io`
  sections of the chip descriptions in `targets/chips/` (see below);
- `microchip/mcp3425` in `lib/drivers/mcp3425.h` (a generated member whose
  channel is an `io::analog::In`);
- `microchip/mcp4728` in `lib/drivers/mcp4728.h` (four `io::analog::Out`
  channels; see [analog outputs](#analog-outputs));
- `solomon/ssd1306` in `lib/drivers/ssd1306.h`;
- `nxp/nca9555`, `tasuki/line-loopback`, `tasuki/i2c-bitbang`, and the
  byte-stream, console, network and remote-bus bindings, in the sections
  below.

The MCU pin lists are marked unverified in their headers until they are
checked against the datasheets.

## YAML subset

Every IO file uses a strict YAML subset. Any document it accepts means the
same thing to an ordinary YAML 1.1 or 1.2 parser; a differential test checks
this against PyYAML when it is installed.

- **Accepted:**
  - one document;
  - block mappings and sequences, including a sequence at its parent key's
    indentation and compact mappings in sequence items;
  - flow mappings and sequences, which may span lines between tokens;
  - plain, single-quoted and double-quoted scalars (quoted scalars on one
    line);
  - comments.
- **All scalars are strings.** Types come from bindings, never from YAML's
  implicit typing: `yes` is not a boolean and `0x68` is not an integer until
  a property type says so.
- **Rejected, with a located error:**
  - anchors, aliases, tags and merge keys;
  - block scalars and complex keys;
  - document markers and directives;
  - tabs outside quotes;
  - duplicate keys (with a note at the first definition) and empty values.
- **Also rejected:** plain scalars that YAML would read differently. That
  covers a `: ` inside a value; a value starting with an indicator character
  (`, [ ] { } # : & * ! | > ? % @ backtick`); and, inside flow collections,
  values containing brackets, `?` or a parenthesised comma (quote these). An
  implicit flow key's `:` must be on the key's line.

## Values, units and expressions

A **quantity** is an exact rational value in SI units with a dimension.
Literals are a number followed by an optional unit: `100 kHz`, `0x68`,
`0b1010`, `64_000_000`, `1e3`, `.5`, `3.3 V`. Units are exactly those listed
in `lib/io/units.yaml`; there is no automatic prefix machinery. Baud
(`Bd`, `kBd`, `MBd`) is a symbol rate, so it has the frequency dimension;
outputs show such values in the unit defined first for that scale (`1 MBd`
prints as `1 MHz`).

Expressions use `+ - * / ^`, parentheses, `min`, `max`, `clamp`, `abs`, and
`$name` references where the context allows them. Rules:
- Exponents are dimensionless integers within ±64.
- Every intermediate value is bounded by 2^96.
- Addition, subtraction and function arguments need matching dimensions.
- A unit follows a number, never a parenthesised expression.
- `degC` is affine. A lone literal (including a signed one, `-40 degC`) is
  an absolute temperature, or a difference where a property declares
  `difference: true`. Using `degC` in arithmetic is an error; use `K`.

**Property types** are `int`, `number`, `bool` (`true`/`false` only),
`string`, `enum` (ordered `values`, weakest first), `pin` (`PB8`),
`instance` (`I2C1`), `line` (a [line reference](#references)), and every
quantity name in `units.yaml` (`frequency`, `voltage`, `information`, …). A
spec may add `default`, `required`, `enum` (allowed values), `min`, `max` and
`description`.

## Interfaces

Each interface in `lib/io/interfaces.yaml` declares:

| Field | Meaning |
| --- | --- |
| `multiplicity` | `multi_drop` (many consumers with distinct attachment keys), `exclusive` (one consumer), or `shared_read` (several, all `shared`) |
| `attachment` | Property specs for the fields a consumer supplies when connecting |
| `key` | The attachment field that must be unique per provided port (required for `multi_drop`) |
| `capabilities` | Property specs a provider may declare |
| `requirements` | What a consumer may require: `{capability, relation}` with relation `<=`, `>=` or `==` (provider relation required; enums compare by order) |
| `satisfies` | Other interfaces whose consumers this one can serve; capabilities must match by name and type |
| `capacity` | An `int` capability that bounds how many consumers one provided port admits (check 7) |

Defined: `i2c` (key `address`, 0x08–0x77), `spi` (key `cs`, a line; `mode`,
`rate`, `order`), `gpio` (satisfies `gpio-in` and `gpio-out`), `gpio-in`,
`gpio-out`, `analog-in`, `analog-out`, `stream`, `ip` (capacity `listeners`:
each consumer is one TCP listener) and `datagram`.

## Bindings

A binding is YAML in a block comment in the header it describes:

```cpp
// clang-format off
/* tasuki-io-binding/1
compatible: microchip/mcp3425
...
*/
// clang-format on
```

MCU bindings are the exception: they come from the chip descriptions in
`targets/chips/` (also listed in `lib/io/bindings.txt`). A chip's `io`
section gives the compatible (`st/<chip>`), driver and GPIO capabilities; its
`pins` become the resource pins and the `gpio` port's named lines, and its
`peripherals` the instances. The checker reports problems at the chip file's
own lines, and the chip file appears in the provenance and depfile like a
header.

- **Block format.** The opening line is exactly `/* tasuki-io-binding/1`.
  The YAML follows at column 1, and `*/` closes the block alone on its line.
  Any other line mentioning `tasuki-io-binding` is an error.
- **Formatting guards.** The `// clang-format off/on` guards are required,
  because the repository style reflows long comments.
- **Several per header.** A header may hold several bindings.
- **Discovery.** Bindings are found by scanning `*.h`/`*.hpp` directly
  inside the directories the build passes. Duplicate compatibles are an
  error, with a note at the first definition.
- **Errors** use the header's own line numbers.

| Key | Content |
| --- | --- |
| `compatible` | `vendor/part`, lowercase. A comma would split the value inside YAML flow mappings, so it is not used. |
| `description` | Text |
| `handles` | `true` for a binding without a driver whose module the application builds: the generator adds `<node>_ports`, the handles of its connected consumed ports (byte streams), and the node needs no platform root. |
| `driver` | `{type, init?, header?, includes?, dependency?}`. `header` defaults to the containing file's include path (relative to `lib/`, otherwise the repository). `type` and `init` are C++ templates for [generated members](#generated-code-and-runtime). |
| `properties` | Property specs |
| `consumes` | Ports: `interface`, `optional` (+ `without: [features]`), `shared` (shared_read only), `span` (I2C only, default 1), `whole` (a multi_drop bus as a whole, see [generated code](#generated-code-and-runtime)), `attachment` (narrowing `min`/`max`/`enum`/`default` of interface fields), `requires` |
| `provides` | Ports: `interface`, `count` (an int expression that may use `$properties`) or `names` (pin lists such as `PA0-PA15`), `capabilities` (values may use `$properties`) |
| `resources` | MCU only: `pins` and `instances`. A binding with resources is a platform root. |

## Descriptions

A description starts with `schema: tasuki-io/1` and may contain:

- **`headers`:** C++ headers the generated code includes, such as board traits
  (`platform/stm32/boards/i2c1.hpp`) or the application's `Event` and
  `Platform` types (`application.h`).
- **`include`:** paths relative to the including file. They are loaded
  depth-first, each once, and cycles are errors that show the include chain.
  A path may contain `$name` for a scalar build variable, for example
  `../../platform/stm32/boards/$board/board.io.yaml`.
- **`variables`:** `{name: {kind: build|runtime, values: [...]}}`. Two build
  variables are built in: `board` (a symbol) and `features` (a list).
- **`devices`:** `{label: {compatible: vendor/part, when: <predicate>,
  renamed_from: <path>, optional: true, auto_reset: <policy>,
  <property>: <value>,
  <port>: <connection>}}`. An `optional` device is present only while
  another present node connects to it (or claims one of its lines). Unused
  optional devices are removed, transitively, before pins are claimed. Board
  files mark their buses optional, so an application builds only the buses
  its devices use.
  Labels match `[a-z][a-z0-9_]*`.
- **`instances`:** `{name: {component: path, when: ..., <param>:
  <reference>}}`.
- **`overlays`:** an ordered list, each item exactly one operation:
  - `set: {node: path, key: value...}` (cannot change `compatible`);
  - `delete: {node: path}`;
  - `replace: {node: path, with: {...}}`.

  An item may add `when:`, which must be decided at build time; the overlay
  applies only when it holds. Every value touched by an overlay records the
  overlay's location.

A **component** file starts with `component: <name>` and declares
`params: {name: {interface, optional}}`. It may contain `devices` and
`instances`, but not overlays. Nodes in an instance are named
`<instance>.<label>`. A component sees only its own labels and its
parameters (`$bus`), never the including file's labels.

**Predicates** (`when:`):
- Operators are `and`, `or`, `not`, parentheses, `true`/`false`,
  `==`/`!=`, the ordering comparisons (for declared ordered values), and
  `has` (for list variables).
- Values are checked against the declared values.
- Build variables come from `--set` and are substituted. A node whose
  predicate is false is absent from the build, with the reason recorded.
- A runtime variable remains as a residual predicate. Check 9 enumerates the
  runtime variants when checking presence; acting on them at run time (a node
  whose predicate is false at init becoming `absent`) is not implemented yet.

**Connections** are written as `provider` (or `provider @ key-value`, for
the interface's attachment key) or `{from: provider, <field>: value...}`.

## References

A reference names a node, optionally a provided port, and optionally one
line: `i2c1`, `bridge.i2c`, `bridge.gpio.2`, `mcu.PD14`, or `$param`.
- **Node.** The node is the longest dotted prefix that names one.
- **Port.** A bare node selects its unique port of the needed interface;
  several matching ports must be named.
- **Line.** A numeric last segment selects an indexed line, checked against
  `count`. A pin name selects a named line. Brackets are not used.
- **GPIO consumers** must select one line.

## Checks

The checker reports every problem found at a stage before stopping. Errors
are compiler-style (`file:line:column: error:`), with notes.

| # | Check | Rule |
| --- | --- | --- |
| 1 | Parse | The [YAML subset](#yaml-subset) |
| 2 | Schema | Each device entry is a declared property or consumed port; required properties and non-optional ports are present; values are typed; defaults are filled |
| 3 | Resolve | Includes, components, overlays and predicates, as [above](#descriptions) |
| 4 | Typing | Each connection resolves to a provided port whose interface equals or satisfies the consumer's; attachment fields are known, typed and complete; line fields resolve to a line. An optional port whose provider is absent, or whose optional parameter is not supplied, stays unconnected. |
| 5 | Graph | Edges run from consumer to provider, including MCU pin and instance claims. The graph is acyclic (a cycle is reported with its path), and every node reaches a platform root. Init order is provider-first, ties in declaration order. |
| 6 | Capabilities | Each consumer requirement holds against the provider's declared capability; an undeclared capability fails |
| 7 | Resources | Attachment keys are unique per provided port. I2C address spans must not overlap. An exclusive line has one consumer. Shared reads are allowed only when every reader declares `shared`. MCU pins (including chip selects and other line references) and peripheral instances are claimed once, and must exist on the description's single MCU node. Signals take part: an input reads its line or channel (shared only when every reader says `shared: true`), an output or inout signal owns it. A provided port whose interface has a `capacity` admits at most that many consumers (TCP listeners on the lwIP stack, for example). |
| 8 | Line class | See [GPIO pins](#gpio-pins-and-the-nca9555) |
| 9 | Presence | A signal whose channel's node is absent is an error, or absent itself when the signal is `optional: true`. Under every combination of runtime variables (at most 4,096, enumerated exhaustively), a present signal's provider is present. |
| 10 | Units and conversions | Each quantity signal's pipeline types dimensionally from the channel (volts with full-scale metadata, otherwise raw codes) through every stage to its `unit`; arguments are typed against `conversions.yaml` |
| 11 | Sampling | No analog channel is sampled faster than its `conversion_time`. Per bus, the sampled channels' cost (`sample_transactions` and `sample_bytes` at the bus rate, plus `latency_per_transaction`) times their rates warns above 50% and fails above 80% of the bus's time. |
| 12 | Identity | See [stable identities](#stable-identities) |

## Stable identities

Apps that need stable IDs across builds supply `io.lock`
(`lock: tasuki-io-lock/1`), which maps node paths to IDs from 1 to 65535.
Blinky omits this optional file. With a lock:
- **Every present node needs an ID.** A new node fails the check until
  `--update-lock` assigns one, so additions and renames arrive as a reviewed
  diff. CI never passes `--update-lock`.
- **IDs are never reused.** A new ID is above every assigned and retired ID.
  Removing an entry by hand requires listing its ID under `retired`.
- **Absent nodes keep their entries.** A locked node that is absent from a
  build is not an error, because one lock serves every build variant (both
  boards).
- **Renames keep the ID.** `renamed_from: <old path>` on a node moves the old
  path's ID to the new path.
- **Signals** have their own ID space under `signals:` (and `retired:
  signals:`), with the same rules.

## Checker and outputs

```sh
python3 tools/io_check.py check examples/stm32_console/app.io.yaml \
  --bindings platform/stm32/bus targets/chips lib/drivers \
    platform/stm32/console platform/stm32/console/usb lib/console \
  --set board=nucleo-h563zi --set features=uart,usb,ssd1306 \
  --include targets/fixtures/bench-h563.io.yaml \
  --lock examples/stm32_console/io.lock \
  --report io_report.txt --dot io.dot --mermaid io.mmd --json io.json \
  --depfile io.d
python3 tools/io_check.py list-bindings --bindings platform/stm32/bus lib/drivers
python3 tools/io_check.py signatures --out signatures.hpp
```

- **Exit status.** `check` exits 1, printing the diagnostics and a count on
  stderr. Outputs are written only after every check passes, and only when
  their content changes.
- **Warnings** (a sampling load above 50%) print to stderr and do not fail.
- **`io_report.txt`:** nodes in init order with IDs and residual predicates,
  connections with attachments, pin and instance claims, signals (index, ID,
  channel, direction, kind, unit, pipeline, period, views), the sampling
  budget per bus, and absent nodes and signals with reasons.
- **`io.json`:** the elaborated model for tools that should not re-run the
  checker (`lib/io/schema/model.schema.json`). `tools/tasuki_io/elaborated.py`
  loads it into typed dataclasses and rejects a mismatched document.
- **`signatures`** writes the C++ that checks every `conversions.yaml` entry
  against `lib/io/convert.hpp` (names, member order, dimensions, inverses);
  the `io-units` test compiles it.
- **`io.dot` and `io.mmd`:** the graph for Graphviz and Mermaid, drawn
  bottom to top. The MCU is highlighted, and absent nodes are dashed.
- **Provenance header.** Each output starts with a comment naming the
  generator and listing the sorted, repository-relative inputs it used: the
  descriptions, the headers of bindings in use, `units.yaml`,
  `interfaces.yaml`, `conversions.yaml` when there are signals, and the lock.
  `io.json` carries the same list in `_meta.inputs`. Identical inputs give
  identical bytes.
- **Depfile.** It lists a superset of those inputs: every scanned header and
  the checker's own source.

**Build integration:**
- The STM32 example (`examples/stm32_console/meson.build`) runs `check` as a
  default target, with the board's binding directories and the resolved
  feature list. A bad description fails `meson compile`, and edits to any
  listed input rerun it.
- `io.svg` is rendered from `io.dot` when Graphviz's `dot` is installed.
- Outputs are written beside the firmware, in an app build's
  `<build>/subprojects/tasuki/apps/app/`.
- The same target writes `io.hpp`, which the firmware compiles.
- Host builds run the checker's tests as the `io_check` test of the `unit`
  suite. The `io` test generates `tests/io/app.io.yaml` into a header with a fake provider,
  then compiles and runs it.

## Generated code and runtime

`check --cpp io.hpp --namespace app` writes one header. Following F5, it
holds declarations and constant data only, with no function bodies:

```cpp
namespace app::gen {
  inline constexpr std::size_t kAdc0Bus = 0;   // i2c1.i2c @ 0x68
  inline constexpr std::size_t kOledBus = 1;   // i2c1.i2c @ 0x3c
  inline constexpr std::array<tasuki::io::NodeInfo, 5> kNodes{...};
  inline constexpr std::array<tasuki::io::Edge, 1> kEdges{...};
  struct Io {
    using I2c1 = tasuki::platform::stm32::I2cController<Event, Platform,
                                                         board::io::I2C1Traits, 80000, 2>;
    Platform& platform;
    I2c1 i2c1{platform, {{{0x68}, {0x3c}}}};
    tasuki::io::Runtime<Event, Platform, I2c1> runtime{"io", kNodes, kEdges, platform, i2c1};
  };
}
```

- **Members.** A node gets a member only if its binding names a driver with
  an `init` template. Members are declared in provider-first order, so each
  initializer names only earlier members.
- **Templates.** `driver.type` and `driver.init` substitute `$property` (a C++
  literal: quantities become integers in SI units, so `80 kHz` becomes
  `80000`), `$port.count` (the number of attached consumers, at least one),
  `$port.size` (the same, but 0 is allowed), `$port.table` (their attachment
  keys in index order; I2C addresses wrapped as `{0x68}`, plain keys such as
  UDP ports bare), `$port.device` (for a consumed port, the handle from its
  provider member, for example `I2c4::device<kExp0Bus>(i2c4)`, or `{}` for an
  unconnected optional port), `$port.bus` (for a `whole: true` port,
  `io::BusPort::of(provider)` or `{}`) and `$path`. `Event` and `Platform`
  resolve in the application namespace.
- **Whole buses.** A consumed port with `whole: true` takes a multi_drop bus
  as a whole (the remote-bus server forwards any address). It has no
  attachment, is left out of the provider's device table and indexes, and
  only one such consumer may take a port.
- **Consumers.** A consumer whose binding has `driver.init` is generated too.
  `exp0` (`drivers::Nca9555`) is built from its I2C4 handle, after its
  provider.
- **Device indexes.** `k<Consumer><Port>` is the consumer's index on its
  provider, in consumer init order. App code passes it to the provider's
  `device<Index>()`.
- **`kNodes`** lists every present node in init order, with its lock ID and
  member index (`NodeInfo::kNoMember` for nodes without a C++ object, such
  as `console` or `oled`).
- **The application** holds a `gen::Io`, built at startup with
  `core::Static<gen::Io> io{platform};` so its mostly-zero buffers stay out
  of `.data` (plain
  `gen::Io io{platform};` works too, at that flash cost), and registers
  `io.runtime` before any module that uses the providers.

**`tasuki::io::Runtime`** (`lib/io/runtime.hpp`, Meson dependency
`tasuki-io`) is a scheduler module named `io`:
- **Ticks.** A 1 ms task calls `tick(now)` on every initialized member that
  has one, in init order, with the platform's microseconds (the runtime takes
  the platform: `Runtime<Event, Platform, Members...>`).
- **Init.** At stage 1 it calls `validate()` on every member, then
  `init(scheduler)` (or `init()`) in member order. Every hook is optional.
  Failures are isolated: a member whose validate or init fails is logged and
  left down (health `faulted`), and so is every member that depends on it
  through the generated edges (health `down`, logged as `x is down: it needs
  y`). Every other member initializes and the runtime's init succeeds, so a
  missing sensor does not take the console's ports with it. The first failure
  is kept (`initialization_failure()`). Only initialized members tick or
  recover. `shutdown()` deinitializes the initialized members in reverse
  order (the application's terminal stop path).
- **Commands:**
  - `io tree` lists every node with init index, lock ID, path, compatible and
    health (`ready`, `faulted` from the member's `faulted()`, `down`, or `-`
    for nodes without a member);
  - `io stats` prints transfer counters for members with `statistics()`;
  - `io scan [bus]` probes 0x08–0x77 on every I2C provider member, or on
    the named node, and prints an ACK map per bus;
  - `io reset [bus]` recovers every I2C provider, or the named one.

  An I2C provider is a member with `acquire`/`release`, `probe` and `reset`.
  A scan or reset leases every selected bus first, at task time, rolling back
  on `busy`, so a client's transaction sequence is never interleaved. Clients
  whose operations are single transactions (the expander) take no lease. A
  probe or reset rejected as `busy` by such a transfer is retried on later
  ticks, up to about one second. Output lines are `I2C1 ACK map …`,
  `I2C scan complete` and `I2C1 reset: ok`.
- **Readiness generations.** Every tick, a member that becomes ready
  (initialized and not `faulted()`) gets the next generation, and `io tree`
  shows it. From the second generation on, which means a recovery, every
  member that consumes it (the generated `kEdges` table) gets `invalidate()`.
  The NCA9555 then rewrites its commanded state.
- **Automatic recovery.** A faulted I2C provider is reset through the same
  leased path as `io reset`, logging `I2C1 faulted: automatic reset`.
  - The first attempt is immediate, then the backoff doubles from 100 ms to
    5 s, starting afresh after each recovery.
  - After three failed attempts it gives up, logging `I2C1 still faulted after
    3 automatic resets: giving up (io reset tries again)` once. A recovery, or
    an `io reset` of that bus, grants fresh attempts. Consumers see the bus
    faulted meanwhile; the SSD1306 module turns its live display off after
    the first failed automatic update, so later frames cost nothing.
  - A node sets its own policy with `auto_reset: {backoff: <time>, max:
    <time>, attempts: <1..254>}`, or turns it off with `auto_reset: off`.
  - A reset's bus clear never drives SCL high. While SCL is held low
    (a missing device on a bus without pull-ups) it polls ever more slowly,
    from 10 µs up to 1 ms, until the 100 ms reset deadline, so a dead bus
    costs about a hundred timer interrupts per attempt, not ten thousand.
  - A bus held low at startup is the first case of this policy; nothing runs
    during module initialization.

**STM32 I2C** (`st/stm32-i2c`) generates
`platform/stm32/bus/i2c_controller.hpp`'s `I2cController`:
- It is parameterized by board traits `board::io::<instance>Traits`, from a
  header the board description lists (`I2C1Traits` in
  `platform/stm32/boards/i2c1.hpp`; the plain `I2C1` is a CMSIS macro). The
  traits hold the peripheral, IRQs, pin setup, recovery pins, TIMINGR and its
  effective rate.
- It `static_assert`s that the description's rate equals the traits' rate.
- The console routes I2C1's IRQs to `components.io.i2c1`, and on the H755
  with `nca9555`, I2C4's IRQs to `components.io.i2c4`. I2C4's traits are
  `I2C4Traits` in `platform/stm32/boards/nucleo-h755zi-q/i2c4.hpp` (PF14/PF15, AF4, its
  own kernel-clock selection). Bus commands are the runtime's `io scan`,
  `io reset` and `io stats`; the earlier `i2c` command module is removed.

## GPIO pins and the NCA9555

**`tasuki::io::gpio::Pin`** (`lib/io/gpio.hpp`) is a deferred line, such as
an expander pin, as a copyable handle over function-pointer operations:
- **Requests.** `write(level)` and `set_direction(direction, level)` record a
  request from task context; switching to output requires the level. The
  provider's tick flushes requests, and `pending()` is true until hardware
  has confirmed them.
- **Reads.** `read()` returns a `Sample`: the last attempt's status and
  `last`, the last good `{level, age}`. `last` is empty until the first
  successful sample (D7).
- **Direction.** `direction()` is the confirmed direction, or empty while
  unknown.
- **Ordering and recovery.** Providers commit an output level before
  enabling the driver, and release a line to input before changing its
  output value. After a failure they re-apply the last commanded state,
  never a default.

**`tasuki::io::gpio::Line`** is an immediate line, such as an MCU pin:
- **Access.** `set(level)` and `get()` are single register accesses, safe
  from task or interrupt context and never waiting. `get()` reads the pin.
- **Configuration.** `configure(mode)` (`input`, `pull_up`, `pull_down`,
  `output`, `open_drain`) is task context only. Calling `set()` before
  `configure(output)` makes the line become an output at that level.
- **Provider.** The MCU node is a generated `tasuki::platform::stm32::Gpio`
  member. A consumer connected to `mcu.PE11` gets
  `Mcu::line<'E', 11>()`, built at compile time over BSRR/IDR.
- **Line class (check 8).** It is the ordinary capability check: a consumer
  that `requires: {line: immediate}` cannot connect to a provider that
  declares `line: deferred`, such as an expander pin.

**`drivers::LineLoopback`** (binding `tasuki/line-loopback`) consumes two
immediate lines joined by a resistor:
- **Check.** In each direction it makes one line a pulled-up input and drives
  the other low, high and low, reading each level one tick later.
- **Afterwards** it returns both lines to pulled-up inputs.
- **Wire fault.** A missing wire reads high at the first low step.

The `wire` module (`wire loopback`, `wire read`) drives it, present when the
fixture has `line-loopback` (`-Dfixture=bench-h755`).

**`drivers::Nca9555<Platform>`** (`lib/drivers/nca9555.h`, binding
`nxp/nca9555`) provides lines 0–15 (P0.0–P1.7):
- **Transfers.** One I2C transaction at a time, each a single transaction,
  so no bus lease; a `busy` controller is retried on the next tick.
- **Startup.** It writes the power-on state (all inputs, outputs high) to
  learn the hardware, and samples both input ports every 10 ms.
- **Failure.** A failed transfer marks it faulted, forgets the hardware
  state, and retries after 100 ms. The first success re-applies the
  commanded state and increments `generation()`.
- **Runtime hooks.** It exposes `faulted()` and `statistics()` to the
  runtime.

**`drivers::ExpanderModule`** (`lib/drivers/adapters/nca9555.hpp`, module
`exp`) provides:
- `exp status`: health, then each port's directions and levels;
- `exp dir`, `exp write`, `exp read`;
- `exp loopback <out> <in>`: for two lines joined by a resistor, drive low,
  high, low and check each level from a sample taken after the write was
  confirmed, in both directions, then return both lines to inputs; 200 ms
  per step.

The H755 bench fixture (`-Dfixture=bench-h755`, fact `nca9555`) adds it and
the `exp` module.

## Bit-banged I2C

`hal::i2c::BitBang<Lines, Timing>` (`lib/hal/i2c/bitbang.hpp`) is an I2C
backend for the same `hal::Controller` as the hardware peripheral. Device
handles, deadlines, probe, statistics, leases, bus-clear recovery and the
`io` tools are therefore shared code, and only the wire engine differs:
- **Lines.** Two open-drain lines (`OpenDrainPin<'B', 8>` on STM32), only
  ever released or driven low.
- **Timing.** Each bit is three Tasuki timer steps:
  - `rise` releases SCL;
  - half a bit later, `fall` waits for SCL high (clock stretching), samples
    SDA and pulls SCL low;
  - 2 µs later, `hold` changes SDA. Many targets need at least 300 ns of
    data hold.
- **Protocol.** START, repeated START and STOP keep half-bit setup and hold.
  Each action is an addressed phase; only the last ends with STOP. A NACK
  ends the transaction with STOP and `nack`, and a released data bit read
  back low gives `arbitration_lost`.
- **Arming.** A timer is always armed with at least 2 µs of lead, retried on
  a fresh clock reading: the clock moves between reading it and arming.
- **Diagnostics.** `counters()` reports polls, steps, early wakes and the
  largest step lateness.

The binding `tasuki/i2c-bitbang` (`platform/stm32/bus/bitbang.hpp`, provider
`BitBangI2c`) takes `scl` and `sda` pins, `rate` (default 20 kHz, at most
40 kHz) and `name`, the bus name the commands print. Pin properties expose
`$pin.port` and `$pin.index` to driver templates.

**Swapping providers.** The console example's `bitbang` variant
(`examples/stm32_console/bitbang.io.yaml`, chosen with `tools/app.py setup
--app examples/stm32_console/bitbang.io.yaml`) includes the normal description
and replaces node `i2c1` with the bit-banged provider on the same pins.
Because the node keeps its label and lock ID, consumers, generated indexes
and commands are unchanged.

**Measured (2026-11-26):**
- **H563.** The unchanged `tests/hil/nucleo-h563zi/test_i2c.py` passes on the
  bit-banged bus: scans, 30 MCP3425 conversions, and command and startup
  recovery from a deliberately interrupted read.

  | Operation | Hardware I2C | Bit-banged |
  | --- | --- | --- |
  | `i2c scan` | 113 ms | 113 ms |
  | `adc sample` (before phase 4) | 63–65 ms | 67–69 ms |

  Those commands have since been replaced by `io scan i2c1` and
  `io read probe_V`.

  The scan is paced by the 1 ms tick, and the sample by the ADC's own
  conversion.
- **H755.** The M7 runs from the 64 MHz HSI. Timer-paced steps land 20–45 µs
  late, so the effective rate is near 9 kHz. A 129-byte SSD1306 page then
  needs about 130 ms, beyond the driver's fixed 100 ms per-page deadline:
  the display test fails on the bit-banged bus, and the CPU load also makes
  the expander on I2C4 time out once at boot. Short transfers and scans
  work. This is the case for deadlines that include transport overhead
  ([design](../design/io.md#small-additions-to-the-transport-contract)).

## Byte streams

UART, USB CDC and TCP carry raw bytes through one interface, `stream`
(exclusive: one consumer per port). Providers are generated members;
consumers (the console, bridges, serial devices) never know which kind of
port they have.

**`io::stream::Port`** (`lib/io/stream.hpp`), a handle used in task context:
`peek()` (the oldest unread bytes, contiguous) and `consume(n)`;
`write(pieces)`, all-or-nothing (a log line is never split), false when it
does not fit; `writable()`, the most one write takes now, and `room_for(n)`;
`session()`, 0 while nothing is connected and a new value on every connection
or reset, when buffers are flushed; `counters()` (bytes each way, dropped input
bytes, dropped writes, line errors); `echo()`, whether the far end is a
terminal that expects device echo; and `lossy()`.

Log lines wait for room. The console delivers a log record only when every
connected port has room for the whole line (plus the erase of a shown input
line), so a burst waits in the logger's queue instead of being dropped at a
port, and only a full queue drops records. The slowest connected port sets the
rate for all of them, and a connected far end that never reads (a host that
opens the USB port but does not read it) stops log output on every port. A
port whose node sets `lossy: true` behaves like a serial line nobody may be
listening to: the console does not wait for it, and a line that finds no room
there is dropped and counted as a dropped write. The UART and USB bindings
take `lossy` (default false); the H503 and H533 bench fixtures set it on the
UART, which their suites do not read. Providers' transfer completion notifies
the platform, so held records go out as soon as room appears.
`io::stream::Ring<N>` is the interrupt-to-task input buffer providers use: a
full ring drops and counts, never blocks.

| Provider | Binding (header) | Node | Notes |
| --- | --- | --- | --- |
| `stm32::UartStream` | `st/stm32-usart` (`platform/stm32/console/uart.hpp`) | `vcp` (each board's ST-LINK UART), feature `uart` | USART3 only so far (board hooks); RX interrupt into a 1 KiB ring, TX DMA double buffer; session 1 from init; echo |
| `stm32::UsbStream` | `st/stm32-usb` (`platform/stm32/console/usb/usb.hpp`) | `usb`, feature `usb` | CDC-ACM; a session per host open or reset; echo |
| `net::TcpStream` | `tasuki/lwip-tcp` (`lib/net/tcp_stream.h`) | `tcp1000` (in `app.io.yaml`), feature `tcp` | One listener, one client; a session per connection; no echo (clients echo locally) |

TCP listeners consume the `ip` port of the lwIP node, `tasuki/lwip`
(`lib/net/udp.h`, node `net`), which also provides UDP sockets; it claims the
ETH instance once. Its `listeners: 4` capability matches lwIP's
`MEMP_NUM_TCP_PCB_LISTEN` (`lib/net/port/lwipopts.h`; `tcp_server.cpp` asserts
the value), so the checker rejects a description with a fifth listener.
Listeners outside the IO layer are described too, as driverless nodes that only
consume `ip`: `tasuki/ota-tcp` (`lib/net/update.h`, port 1001) and
`tasuki/file-transfer-tcp` (`lib/net/file_transfer.hpp`, port 1002). The
application still constructs those services itself, on the same port. The
STM32 example's `tcp1000`, `ota_tcp`, `files_tcp` and `tcp2000` use all four
when the `tcp`, `ota`, `file-transfer` and `stream-bridge` features are all
selected.

**The console** (`tasuki::console::Console<Event, Platform, N>`,
`lib/console/console.hpp`) works over any subset of ports: one command
source and log subscriber; every log line to every connected port; per port
its own line collection, echo (where `echo()`), and a fresh line at each new
session; input polled round robin, one line per tick. The description's
`console` node (`tasuki/console`, `port0` to `port3`, all optional) has no
driver but `handles: true`, so the checker reserves its ports and the
generator adds `std::array<io::stream::Port, N> console_ports` (the connected
ports, in port order) to `gen::Io`; the composition builds `Console terminal{platform,
io.console_ports}`. The STM32 console's `console` takes `vcp` (each board
file's ST-LINK UART, named by role whatever its instance), `usb` and
`tcp1000` (the application's TCP port), each present with its feature. `stm32::UartConsole<Event>` remains
a standalone UART console for programs without a description.

**`io::StreamBridge`** (`tasuki/stream-bridge`, `lib/io/stream_bridge.hpp`)
copies bytes both ways between ports `a` and `b`, in atomic writes of up to
512 bytes that fit the destination; bytes wait in the source while the
destination is full or disconnected. The console's `stream-bridge` feature
bridges `tcp2000` (TCP 2000) to `usb`; the console example's overlay that
gives the console its `usb` port applies only without `stream-bridge`
(`when: features has usb and not (features has stream-bridge)`), so the
console keeps `vcp` and `tcp1000`. On the fixture the host echoes the USB serial device with `socat
<device>,raw,echo=0 PIPE`, so TCP bytes return through both providers and the
bridge.

USART3 on PD8/PD9 is the ST-LINK virtual COM port on both boards; `baud`
records the rate board code sets (`main.c`), which the checker does not yet
compare. Serial devices with their own UART instances need further board
hooks.

## Signals

Signals are typed, named values above the device layer. A signal names one
provider channel; no device can name a signal. Descriptions declare them in a
top-level `signals:` map (names may carry unit suffixes, such as `probe_V`):

```yaml
signals:
  button: {from: mcu.PC13, sample: {period: 20 ms}}                  # in, level
  led1: {to: mcu.PB0, active: high, readback: true, sample: {period: 100 ms}}
  relay: {to: exp0.gpio.3, active: low}                              # out, bool
  sense: {at: exp0.gpio.4, modes: [in, out], initial: in, sample: {period: 50 ms}}
  probe_V: {from: adc0.ch.0, unit: V, sample: {period: 200 ms}}
  temp:
    from: adc0.ch.0
    unit: degC
    convert:
      - divider: {r_top: 10 kohm, r_bottom: unknown, v_ref: 2.048 V}
      - ntc_beta: {r0: 10 kohm, t0: 25 degC, beta: 3950 K}
    filter: {ewma: {alpha: 1/8, max_step: 2 K}}
    range: [-40 degC, 125 degC]
    sample: {period: 1 s}
```

**Direction** is fixed by the channel key and is the C++ handle type:
`from:` is `in` (`InputRef<T>`), `to:` is `out` (`OutputRef<T>`), and `at:`
is `inout` (`InoutRef<T>`), which also needs `modes: [in, out]` and
`initial: in` (an inout signal starts as an input; switch it with
`set_mode(out, value)`) and a provider declaring `switchable: true`. An
explicit `direction:` must agree.

**Start levels and on-chip pins first.** A GPIO output may declare
`initial:`, the level it is driven to at startup: `on` or `off` for a bool
signal, `high` or `low` for a level signal. On-chip (MCU) lines are set up
before any device initializes: their line modes, inout initial modes and
start levels are applied first (`Signals::init_early()`), so board and
fixture pins, such as a device's power switch or reset line, are in order
before devices are probed. An output with a start level may add `settle:`
(up to 100 ms), and devices wait for the longest settle before they
initialize, for a supply and its pull-ups to rise:

```yaml
signals:
  exp0_power: {to: mcu.PG8, active: high, initial: on, settle: 10 ms}
```

Signals on device channels (an expander pin) start after their provider,
as before. Outputs without `initial:` are not driven until written.

**Kinds** (one native C++ type each, never through a float):

| Channel | Kind | C++ type |
| --- | --- | --- |
| GPIO line without `active:` | `level` | `io::gpio::Level` |
| GPIO line with `active: low` or `high` | `bool` | `bool` (true is asserted) |
| `analog-in`, no `unit:` or `convert:` | `int` (signed codes) or `uint` | `std::int32_t` / `std::uint32_t` |
| `analog-in` with `unit:` (and optional `convert:`) | `quantity` | `io::units::Quantity<D>` (SI float) |

An explicit `kind:` that contradicts this is an error. The pipeline input is
volts when the channel declares `bits` and `full_scale` (code × full scale /
2^(bits−1) for signed channels, 2^bits otherwise), otherwise the raw code.

**Other keys:** `sample: {period}` (required for `in` and `inout`, and for
`readback`); `readback: true` (outputs; the provider must declare
`readback`); `mode:` (a line mode applied by the signal layer: `input`,
`pull_up`, `pull_down` for inputs, `output` or `open_drain` for outputs;
pulls need an immediate line); `range: [low, high]` in the signal's unit;
`filter:`; `shared: true` (inputs sharing a channel); `when:`, `optional:
true`, `renamed_from:` and `description:`.

**Conversions and filters** come from `lib/io/conversions.yaml`: `linear`
(gain, offset), `scale` (factor), `divider` (r_top, r_bottom, v_ref; exactly
one resistor is `unknown`), `ntc_beta` (r0, t0 absolute, beta), and the
filter `ewma` (alpha, max_step). Signatures may use dimension variables (`X`,
`Y`, and `S` for a filter's signal dimension) that the input and arguments
bind. Each stage is generated as a structural aggregate of SI floats and the
pipeline as `io::convert::Run<Stage{...}, ...>` (`lib/io/convert.hpp`),
which `static_assert`s that each stage's input is the previous output.

**Views** are read-only extras the handle type carries (`views::…` flags):
`raw` (the channel code) and `volts` for analog inputs with full-scale
metadata, `floating` for quantities, `level` for `bool` (before polarity),
and `readback` for outputs that declare it. `read_volts`, `read_raw`,
`read_level` and `read_back` compile only on handles with that view, and
writing an input does not compile.

**Generated code.** With signals, `io.hpp` adds `kSignals` (an
`io::SignalInfo` per signal), `gen::signals::<name>` handles, and in `Io` the
provider channels (`Mcu::line<'C', 13>()`, `exp0.pin(3)`, `adc0.channel(0)`),
the signal state and `io::Signals<Platform> signals`. The runtime calls
`signals.init_early()` before any device initializes (on-chip lines, then the
longest `settle`), `signals.init()` after every provider initialized (the
other signals' line modes, inout initial modes and start levels) and
`signals.tick(now)` after the providers each 1 ms.

**`io::Signals`** (`lib/io/signal.hpp`), task context only:
- **Reads.** `read(ref)` returns `Sample<T>{status, last}`. `status` is the
  most recent attempt (`ok`, `not_attempted`, `device_error`,
  `out_of_range`, `absent`, `inactive`); `last` is the most recent success
  with its age at the moment of `read()`, measured from the capture time the
  provider reports. A never-read signal has no `last`, so no value and no
  age (D7). A failing channel keeps `last`, which keeps ageing. An
  out-of-range value sets the status without replacing `last`; the raw view
  still shows it.
- **Sampling.** Each due signal is acquired on the tick: an MCU line by one
  register read, an expander pin from its provider's sample cache, an
  analog channel by `request()` and a later `result()`. A busy converter, or
  a conversion rejected as busy because the bus is leased (`io scan`), is
  retried on the next tick.
- **Writes.** `write(ref, value)` on an MCU line sets the level and, the
  first time, configures the line as an output, level first. On a deferred
  pin it is a request: `read()` keeps the last confirmed value and
  `pending()` is true until the provider confirms. An output never written
  has no `last` and stays at its hardware reset state.
- **Modes.** `set_mode(ref, Mode::in)` and `set_mode(ref, Mode::out,
  value)`; `out` without a value is `invalid_argument`. A second request
  while one is pending is `busy`. `mode(ref)` returns `{commanded,
  confirmed}`. A confirmed change clears `last`. `write` in `in` mode is
  `wrong_mode`.
- **Untyped access.** `read_any`, `write_any`, `set_mode_any` use
  `io::Value`, a `std::variant` of the native kinds (`QuantityValue` holds
  SI). A kind mismatch or an input is `invalid_argument`.

**Console** (`io` module):
- `io signals` lists every signal with ID, direction, kind and last value.
- `io read <signal>` prints the value in its display unit, its age and the
  last attempt's status (`probe_V: 1.63050 V, 43057 us old (last attempt
  ok)`, or `never read (not_attempted)`), plus readback and mode where they
  apply.
- `io write <signal> <value>` takes `low`/`high` for levels and
  `true`/`false` (or `on`/`off`, `1`/`0`) for bools.
- `io mode <signal> [in | out <value>]` shows or sets an inout mode.
- `io stats` adds each input's achieved sample rate against its declared one.

### Analog outputs

An `analog-out` channel (interface capabilities `bits`, `full_scale`,
`readback`; exclusive) takes `to:` signals only:
- without `unit:` the kind is `uint`: raw codes, rejected above
  `2^bits − 1`;
- with `unit:` it is a quantity. The pipeline runs from the signal's unit to
  the channel's volts (the reverse of an input), and must end in voltage. A
  written value outside `range:` is rejected, as is one whose code would be
  negative or above the maximum: values are never clamped. The code is
  `round(volts / (full_scale / 2^bits))`.
- `readback: true` (with `sample: {period}`) reads the code back through the
  inverse pipeline, so every stage must declare `inverse` in
  `conversions.yaml`. `read()` keeps the last confirmed commanded value;
  `read_back()` shows the quantized observed one.

```yaml
devices:
  dac0: {compatible: microchip/mcp4728, bus: i2c1 @ 0x60, gain: 2, full_scale: 4.096 V}
signals:
  valve_pct:
    to: dac0.ch.0
    unit: percent
    convert: [{linear: {gain: (1.7288 V - 0.4 V) / 100 percent, offset: 0.4 V}}]
    range: [0 percent, 100 percent]
    readback: true
    sample: {period: 100 ms}
```

`io::analog::Out` (`lib/io/analog.hpp`) is a deferred handle: `write(code)`
records a request, `pending()` is true until hardware holds it, and
`readback()` is the code last read back. `io write <signal> <value>` takes a
code for `uint` signals and a decimal in the display unit for quantities.

**`drivers::Mcp4728<Platform>`** (`microchip/mcp4728`):
properties `vref` (`internal` or `vdd`), `gain` (1 or 2) and `full_scale`
(2.048 V × gain with the internal reference, VDD otherwise; the checker
does not cross-check it against `vref` and `gain`). Its tick reads the
24-byte register stream and checks every header (channel, register select,
address bits) before trusting the device, sends one multi-write of every
channel whose commanded code differs from hardware (reference and gain bits,
power-down off, immediate update), and reads back every 100 ms. A failure
faults it, forgets what hardware holds and retries after 100 ms; recovery
(or `invalidate()`) re-applies the commanded codes. A channel never written
keeps its power-on value. EEPROM writes, address programming (which needs
LDAC timing) and power-down are not implemented; LDAC must be held low.
There is no MCP4728 on the fixtures: it is covered by the checker and host
tests only.

**The STM32 console's signals:** both board descriptions declare `button`
(B1 on PC13, `level`, every 20 ms) and `led1`–`led3` (LD1–LD3, `bool`, active
high, readback every 100 ms); `board button` and `board led` still drive the
same pins directly. The H563 bench fixture (`bench-h563.io.yaml`) adds
`probe_V` (the MCP3425 in volts, every 200 ms), which replaced the `adc`
module's `adc sample`. On the 80 kHz I2C1, one MCP3425 sample costs 6.525 ms of bus time
(3.3% at 200 ms). The `io` runtime is now part of every console build.

## Remote bus

A board serves its I2C bus and some MCU lines to other boards over UDP, and
uses theirs as ordinary providers (design: "Tasuki remote-bus protocol").
The two-board bench describes both halves in its fixtures
(`targets/fixtures/pair-h563.io.yaml`, `pair-h755.io.yaml`); the nodes imply
the `remote-bus` feature.

```yaml
devices:
  net: {compatible: tasuki/lwip, instance: ETH, optional: true, when: features has net}
  serve563: {compatible: tasuki/remote-bus-server, name: h563, net: net @ 5701, i2c: i2c1, line0: mcu.PG4}
  # on the other board:
  h563: {compatible: tasuki/remote-bus, server: h563, rate: 80 kHz, net: net @ 5702, auto_reset: off}
  radc: {compatible: microchip/mcp3425, bus: h563 @ 0x68}
signals:
  remote_V: {from: radc.ch.0, unit: V, sample: {period: 200 ms}}
  remote_led: {to: h563.gpio.0, active: high, readback: true, sample: {period: 100 ms}}
```

**Datagrams.** `net::Datagram` (`lib/net/datagram.h`) is a socket handle
with no lwIP dependency, used in the network service's task context.
The lwIP node, `tasuki/lwip` (`net::UdpSockets`), gives each consumer a socket bound to
its port (the `datagram` interface, keyed by port), bound once the default
interface is up with an address, closed when it goes away, with a bounded
receive queue (two datagrams of up to 1280 bytes). IP fragmentation is off,
so a datagram must fit one frame.

**Wire format, version 1** (`lib/io/remote/protocol.hpp`, little-endian):
`version u8 | kind u8 | flags u8 | session u16 | seq u16 | port u16 | op u8 |
len u16 | payload | trailer_len u8 | trailer | crc32 u32`. Kinds are request,
reply, discover and announce; operations are describe, xfer (an action list
of writes with their bytes and reads with their lengths, on one address),
probe, reset, gpio_write, gpio_read and gpio_direction. A reply's first
payload byte is a `hal::Status` value, or a protocol error (`unsupported`,
`unknown_port`, `bad_request`). Version 1 sends `flags = 0` and no trailer;
a request or discover with either is answered `unsupported`, before anything
else in it is acted on (D3: the reserved authentication placeholder). `tools/tasuki_io/remote.py` is the reference;
`tests/io_remote/vectors.txt` holds frames both codecs must agree on.

**`io::RemoteBusServer`** (`tasuki/remote-bus-server`), a generated member:
- Port 1 is the served I2C bus, taken `whole` (any address, through
  `transfer(address, ...)`, under the bus lease); port 2 the served lines,
  `line0` to `line3` (MCU lines; a direction request latches the level
  before enabling the driver).
- It answers a broadcast discover carrying its `name` with an announce, and
  describe with its ports, the bus rate and 1024-byte limits.
- One outstanding request per port: a new sequence number while one is in
  flight is answered `busy`, a repeat of the last answered one gets the
  cached reply, so a retransmission never replays a write. A bus busy with
  another local client is retried for 20 ms.
- Its session is chosen from the clock at the first tick, so it changes
  across resets.

**`io::RemoteBus`** (`tasuki/remote-bus`), a generated provider of the
server's I2C bus (`device<Index>`, probe, reset, so `io scan/reset` work)
and four deferred lines (`pin(i)`):
- **Link.** A state machine discovers the server by broadcast (or uses
  `address`), checks the describe reply's I2C rate against `rate`, and is up
  until three requests in a row expire or a reply carries a new session.
  `faulted()` is true while down; the runtime's readiness generation then
  invalidates consumers. Recovery is its own, so nodes set `auto_reset: off`.
- **Transfers.** `start()` (task or interrupt context) checks 16 actions and
  1024 bytes each way, then returns ok, `busy` or `unavailable`. The tick
  sends it and retransmits with the same sequence number every 30 ms. The
  deadline is the driver's timeout (or the HAL estimate) plus 50 ms from
  acceptance; at expiry the status is `timeout`, or `uncertain` when the
  request carried a write and was sent. A server restart ends the request
  in flight the same way.
- **Completion** is delivered in interrupt context: the tick copies reply
  bytes into the caller's buffers and arms a 1 µs scheduler timer, whose
  callback (the HAL interrupt domain) calls the consumer.
- **Lines** are requests flushed one per round trip; read() returns the last
  sample, refreshed every 20 ms for lines in use. After a restart the last
  commanded direction and level are re-applied.
- `io stats` adds its round trips (count, average, maximum).

`hal::Status` gains `unavailable` (not ready, link down) and `uncertain` (a
write may or may not have arrived); drivers must not blindly replay an
`uncertain` transaction.

**The STM32 console** (feature `remote-bus`, which needs `net`): each board
serves its I2C1 and LD3 (so its `led3` signal is absent) on UDP 5701, and
uses the other's from 5702. The H755 reads the H563's MCP3425 as `remote_V`
and drives the H563's LD3 as `remote_led`; the H563 drives the H755's SSD1306
with a second `display` module and the H755's LD3 as `remote_led755`.
Measured on the LAN fixture (2026-11-27): remote and direct MCP3425 medians
equal (1.630500 V); round trips H755→H563 average 3.4 ms (max 6 ms), H563→H755
with 129-byte panel pages average 5.1 ms (max 18 ms).

## Not yet implemented

The following are designed in
[io.md](../design/io.md#original-design-intent-not-yet-built) but not
implemented, and no current check enforces them:
- **Generated consumers (partly):** the expander and the MCP3425 are
  generated; the SSD1306 is still constructed by an application module from
  a generated device handle.
- **Remote bus:** SPI serving (`RemoteSpi`), signed or authenticated frames
  (the reserved trailer), serving expander pins, and serving more than one
  bus per server.
- **Runtime variables at runtime:** check 9 enumerates them, but nothing yet
  latches a runtime variable's value at init or makes nodes absent from it.
- **Signals:** exclusive groups and configurable channels, the `enum` kind,
  synthetic signals, the `scale:` float view of raw codes, calibration
  stages, signal overlays, signals inside components, and autonomous
  (provider-pushed) sampling.
- **Byte streams:** UART instances other than the console's USART3, line
  settings (`configure`), flow control, RS-485 direction, serial devices
  (a GPS, Modbus), and serving a stream over the remote bus.
- **Transfer splitting and capability queries:** the binding `chunk`
  field and `Device::capabilities()`. Drivers state fixed
  `max_write`/`max_read` requirements today.
- **Serialization domains:** `device.lease()` and checker-computed domains.
  Leases are per I2C provider (`acquire`/`release`), and the sampling
  budget (check 11) is per bus.
- **Sampling plan:** signals are polled when due on the 1 ms tick; there is
  no generated, load-balanced plan, and `io.age(id)` is not provided (use
  `Sample::last->age`).
- **Readiness and recovery:** the `initializing` and `degraded` health
  states and per-node `Readiness` values, readiness-change events,
  failure-counting recovery (`recovery: {after_failures, ...}`) with
  failure attribution, and deadline allowances computed from declared
  `latency` capabilities (the remote bus adds a fixed 50 ms).
- **Resource claims:** DMA streams and IRQ vectors are not claimed by
  check 7.
