# DaveOS IO layer: detailed design

Status: **draft for review**, 2026-11-26. Nothing here is implemented yet.
This document proposes `daveos::io`, a typed description language and a
generated C++ composition layer. It replaces the job that `ioconfig` does in
the Form g2 firmware (`~/form/g2/fw`) and builds on the existing
[SPI/I2C HAL](../spec/platforms.md#spi-and-i2c-hal).

## Contents

- [Goals and non-goals](#goals-and-non-goals)
- [Lessons from ioconfig](#lessons-from-ioconfig)
- [Architecture overview](#architecture-overview)
- [The description language](#the-description-language)
- [Bindings](#bindings)
- [Static checking](#static-checking)
- [Runtime: interfaces and providers](#runtime-interfaces-and-providers)
- [Runtime: bridges](#runtime-bridges)
- [Runtime: lifecycle, readiness and recovery](#runtime-lifecycle-readiness-and-recovery)
- [Runtime: the signal layer](#runtime-the-signal-layer)
- [Runtime: byte streams](#runtime-byte-streams)
- [Generated code](#generated-code)
- [The elaborated model and tooling](#the-elaborated-model-and-tooling)
- [Host, fake and SIL builds](#host-fake-and-sil-builds)
- [Worked example](#worked-example)
- [Alternatives considered](#alternatives-considered)
- [Phasing](#phasing)
- [Decisions](#decisions)
- [Open questions](#open-questions)
- [Two-board fixture](#two-board-fixture)

## Goals and non-goals

### Goals

1. **One checked description of a board's IO.** It covers MCU peripherals,
   external chips, the buses connecting them, and the named application
   signals. Every reference is typed and resolved before any C++ is generated.
   Errors point at a file and line.
2. **Device and signal layers are separate.** The device layer describes
   hardware: chips, buses, pins, channels. The signal layer sits strictly on
   top of it. It describes named, unit-bearing application values bound to
   device channels. Devices never refer to signals.
3. **Bridges are uniform.** A driver talks to an *interface* (I2C, SPI, GPIO,
   analog channel...). It does not talk to a controller. Anything that provides
   that interface can back the driver: an MCU peripheral, bit-banged pins, a
   SPI-to-I2C bridge chip, a 10BASE-T1S remote node, or another DaveOS board
   over Ethernet. A bridge is simply a device that consumes one interface and
   provides another. Nesting depth is arbitrary.
4. **Fits DaveOS conventions.** C++20, no heap, no exceptions, passive
   constructors, explicit init, nonblocking async operations with the
   [F3 contract](fundamentals.md#f3-async-operation-and-ownership-contract),
   `core::StateMachine` for long operations, and
   [F5](fundamentals.md#f5-composition-mechanism): the generator emits data and
   declarations, never behavior.
5. **One machine-readable model for every tool.** Protobuf generation,
   schematic comparison, telemetry and signal tracing all read the same
   versioned, elaborated JSON model. Today each ioconfig tool reverse-engineers
   the generator's private dictionary instead.

### Non-goals (initially)

- Runtime-discovered topology (hot-plug or enumeration). The topology is fixed
  at build time. *Presence* of a node may be decided at runtime (see
  [variants](#presence-and-variants)).
- Pin-mux, alternate-function and clock-tree configuration of the MCU itself
  (**decided**). Board code (Cube output, `board_config.h`, board wrapper
  types) keeps that job. Alternate-function tables are specific to each chip
  and package and would need a large table per MCU family.
  - The description only *claims* pins and peripheral instances, by name, so
    the checker can detect conflicts.
  - The per-MCU resource table is just a list of valid pin names and
    peripheral instances. It says nothing about which pin can serve which
    function. Whether a pin can actually be SCL for I2C1 remains a board-code
    responsibility, checked on hardware.
- Target/slave modes for SPI and I2C. They are out of scope, as in the HAL.
- Preemptive or blocking access. Everything stays cooperative and async.

## Lessons from ioconfig

This section summarizes a survey of g2 `main` and the `dgj/FERN` branch.
Paths are relative to `~/form/g2/fw`.

**What worked and must be kept:**

- **Transport-blind chip drivers.** `zmu2/ioconfig/sam2.yaml` (NCA9555,
  ADS7138s, HDC3020, LPS22, ND210s) is included *unchanged* by three targets.
  In each, `i2c_bus_sam` is something different: an SC18IS604 SPI bridge, MCU
  I2C1, or an AD3301 E2B node over 10BASE-T1S. Devices name only the bus.
- **Two-stage scaling** (raw to pin volts, then pin volts to engineering
  units) with declarative conversion and filter names.
- **Presence variants** that cascade through references.
- **Freshness tracking**: knowing when each signal was last updated.
- **One description driving several consumers** (C tables, a JSON name map,
  protobuf, alerts, telemetry).

**What went wrong, and the design rule each problem implies:**

| ioconfig problem | Design rule here |
| --- | --- |
| Peripheral and signal namespaces are interleaved. Chip selects, mux lines and `nint` are `output_*`/`input_*` signals referenced by device configs, so init order has to be hand-phased (`generic_output.c:346-404`). | Devices consume *lines and channels*, never signals. Signals reference devices and nothing references signals. Init order is a topological sort of the device graph. |
| The set of transports is closed. Each bridge kind is another field on `i2c_bus` (`handle`/`bridge`/`e2b_node`), with an "exactly one of" check, an `I2C_BUS_HAS_*` macro and an if-chain in `_dispatch`. | Interfaces are open: any binding may `provide: i2c`. Dispatch goes through the existing `hal::Device` operations table, with no transport enum. |
| Only one bridge hop is in the graph. The E2B node implicitly uses whatever `eth.h` is linked, and the SC18IS604 names a raw `SPI_TypeDef`. | Every hop is a node. A bridge *consumes* an interface instance from the graph, so chains of any depth are explicit and checkable. |
| "Bridged" means SC18IS604 specifically. Latency differences are handled with per-target defines (`ADS7138_DIRECT_TASK`, a 100 ms timeout floor in `e2b_node.c`). | Providers declare **capabilities and costs** (latency, maximum transfer, NACK fidelity, completion context). The checker and the sampling planner use them. |
| Bridge quirks leak into the driver API (`i2c_link_write_idempotent`, `read_side_effect_free`). | Drivers state their *requirements* in the binding (for example "needs repeated START"). Bridges absorb their quirks internally or fail the build check. |
| Bus readiness is implicit. E2B is handed out "untried" and the app re-runs `nca9555_gpio_init()` on the first tick. Bridge recovery uses a hard-coded step list (`spi2c_reinit.c`). | Every provider has an explicit readiness state with a generation counter. Consumers re-initialize when their parent's generation changes. Order comes from the graph. |
| Field names inside `source_data`/`dest_data`/`args` and cross-references are unchecked. They are left to the C compiler or silently set to zero. Address and pin collisions are undetected. | Every property has a schema. Every reference is resolved and type-checked. Resource conflicts are build errors. |
| `deep_merge` concatenates lists, has no delete, and drops source locations. `signal_graph` re-parses raw YAML text with regexes to get provenance. | Overlays use explicit operations. Every value carries its source location into the elaborated model. |
| Raw C expressions sit in YAML strings (`m: (((1.7288f - 0.4f) / 2.048f))`). | A small, side-effect-free expression language with units is evaluated by the checker to constants. |
| Signal enum order comes from a sort by type string, so adding a signal renumbers everything, including positional protobuf field numbers. | Stable identities: declaration order plus a committed ID lock file. The checker refuses silent renumbering. |
| Generator and runtime hard-code per-driver knowledge (`missing_peripheral_field_value`, provenance field-name guesses, `analog_util.c` switches, Python sets of "digital" types). | All per-type knowledge lives in that type's binding, and tools read it from the model. |
| Scalar reads return 0 on failure, and freshness is a separate call. A signal that has *never* been read successfully reports its age as time since boot, which looks like a real (old) reading. Staleness thresholds are baked into the description. | Reads return a `Sample`: the last attempt's status, plus an *optional* last good reading with its age. A never-read signal has no reading and so no age. Freshness policy (how old is too old) belongs to the caller. |
| The E2B remote sampler (SMC) cannot coexist with request/response I2C. | Remote autonomous sampling is a separate *provided interface* (channels), mutually exclusive with `i2c` on the same node; see [bridges](#remote-autonomous-sampling). |

## Architecture overview

```
 ┌───────────────────────────────────────────────────────────────┐
 │ Application modules                                           │
 │   io::Input<degC> board_temp;  io::Output<Percent> valve;     │
 ├───────────────────────────────────────────────────────────────┤
 │ Signal layer  (daveos::io::signal)                            │
 │   binding to a channel, conversion pipeline, units, filter,   │
 │   sampling plan, last-good reading + age, stable IDs, metadata│
 ├───────────────────────────────────────────────────────────────┤
 │ Channel interfaces (daveos::io)                               │
 │   gpio::Line  gpio::Pin  analog::In  analog::Out  quantity::In│
 ├───────────────────────────────────────────────────────────────┤
 │ Device layer: drivers and bridges (daveos::drivers)           │
 │   Mcp3425  Nca9555  Sc18is604  Ad3301  RemoteBus  BitBangI2c  │
 │   each CONSUMES interfaces and PROVIDES interfaces            │
 ├───────────────────────────────────────────────────────────────┤
 │ Transport interfaces (daveos::hal)                            │
 │   i2c::Device  spi::Device  gpio::Line  net::Datagram         │
 ├───────────────────────────────────────────────────────────────┤
 │ Platform providers (daveos::platform::*)                      │
 │   hal::Controller<stm32h5::I2cBus,...>  stm32 GPIO  lwIP UDP  │
 └───────────────────────────────────────────────────────────────┘
```

The core abstraction is a directed acyclic graph of **nodes**.

- **Node:** an instance of a binding (`compatible`).
- **Consumed port:** an interface instance that the node needs, such as an
  I2C attachment at an address, a SPI attachment with a chip select, a GPIO
  line, or a datagram endpoint.
- **Provided port:** an interface instance that the node offers to other
  nodes. Examples: an I2C bus, a set of GPIO lines, a set of analog channels.

An MCU I2C controller is a node that consumes pins and provides `i2c`. An
SC18IS604 consumes `spi` (and optionally a reset `gpio-out` and an IRQ
`gpio-in`), and provides `i2c` plus six GPIO lines. An MCP3425 consumes `i2c`
and provides one `analog-in` channel. A signal consumes a channel and is a
leaf.

There is no special "bus" or "bridge" category. Both are ordinary
consume/provide relationships. This one decision removes most of ioconfig's
special cases.

## The description language

### Surface syntax

Descriptions are **strict YAML**, parsed by a loader that:

- keeps file, line and column for every scalar and mapping;
- rejects duplicate keys, YAML anchors, aliases and merge keys (`<<`), tags,
  and implicit type coercions such as `no`, `on` or `0o17`. Scalars are typed
  by the binding, not by YAML guessing;
- accepts only top-level keys known to the schema. An unknown key is an
  error, not a place to park anchors.

The [alternatives](#alternatives-considered) section explains why this is YAML
and not DTS, CUE or a Python DSL. The surface syntax is deliberately thin: the
checker works on an intermediate representation (IR), so a second front end
could be added later without touching the checker or the generator.

### Files

| File | Contents |
| --- | --- |
| A YAML block comment at the top of each driver or platform header (e.g. `lib/drivers/mcp3425.h`, `platform/stm32/bus/driver.h`); see [Bindings](#bindings) | One binding per compatible: schema, consumed/provided ports, capabilities, driver type. Shared by all boards. |
| `lib/io/interfaces.yaml` | Interface kinds and their attachment schemas (`i2c`, `spi`, `gpio`, `analog-in`, ...). |
| `lib/io/units.yaml`, `lib/io/conversions.yaml` | Unit dimensions and the conversion/filter library signatures. |
| `platform/<board>/board.io.yaml` | MCU resources and on-board devices. |
| `<component>.io.yaml` | Reusable device subgraphs, for example a sensor daughterboard. They are parameterized by the ports they attach to. |
| `<app>/app.io.yaml` | The top-level description: includes, instantiations, overlays, signals. |
| `<app>/io.lock` | Committed stable IDs (see [stable identity](#stable-identity)). |

### Nodes

```yaml
schema: daveos-io/1
include:
  - platform/stm32/nucleo/h563/board.io.yaml

devices:
  i2c1:                              # node label: unique, [a-z][a-z0-9_]*
    compatible: st/stm32-i2c
    instance: I2C1                   # checked against the MCU resource table
    pins: {scl: PB8, sda: PB9}
    rate: 100 kHz
    recovery: true                   # supplies bus-clear GPIO hooks

  adc0:
    compatible: microchip/mcp3425
    bus: i2c1 @ 0x68                 # consumed port "bus": i2c, address 0x68
    gain: 1

  oled:
    compatible: solomon/ssd1306
    bus: i2c1 @ 0x3c
    size: 128x64
```

The `<port>: <provider> @ <attachment>` form is shorthand. The long form is:

```yaml
    bus: {from: i2c1, address: 0x68}
```

A compatible is written `vendor/part`, not Zephyr's `vendor,part`. A comma
would end the value inside a flow mapping (`{compatible: microchip,mcp3425,
...}` splits at the comma), so every compact device line would need quotes.

The attachment schema (`address` for I2C; `cs`, `mode` and `rate` for SPI)
comes from the interface definition. A provider that offers several ports of
the same kind uses a dotted name: `bridge0.i2c`, `exp0.gpio.3`,
`adc_mux.ch.2`. A numeric last segment selects one line or channel of an
indexed port, and a pin name selects a named line (`mcu.PD14`). Brackets
(`gpio[3]`) are not used: inside a `{...}` flow mapping YAML would need them
quoted.

### Units and expressions

Quantities are written with units: `100 kHz`, `10 ms`, `3.3 V`, `115 kohm`,
`25 degC`. The checker knows each unit's dimension and scale. A property
declared as `frequency` rejects `10 ms`.

Expressions are a pure subset: `+ - * /`, parentheses, unit-bearing literals,
references to constant properties (`$.vref`), and a few functions (`min`,
`max`, `clamp`). They are evaluated at check time to exact rationals, then
emitted as `constexpr` values. Any expression whose value cannot be known at
check time is an error. Raw C is never pasted into output.

```yaml
    convert:
      - linear: {gain: (1.7288 V - 0.4 V) / 2.048 V, offset: 0.4 V}
```

### Reusable subgraphs (components)

Components replace ioconfig's include-and-redefine-the-bus trick with
explicit parameters:

```yaml
# components/sam2.io.yaml
component: sam2
params:
  bus: {interface: i2c}             # the only thing the board must supply
  irq: {interface: gpio-in, optional: true}

devices:
  exp:   {compatible: nxp/nca9555,   bus: $bus @ 0x20, irq: $irq}
  adc_a: {compatible: ti/ads7138,    bus: $bus @ 0x10}
  rh:    {compatible: ti/hdc3020,    bus: $bus @ 0x44}
  baro:  {compatible: st/lps22hh,    bus: $bus @ 0x5c}

signals:
  h2a_diff_press_Pa:
    from: adc_a.ch.0
    unit: Pa
    convert:
      - sdp816_pa: {vdd: 3.1448 V, scale: 133 Pa, range: [-125 Pa, 125 Pa]}
```

Using a component:

```yaml
instances:
  sam:
    component: components/sam2.io.yaml
    bus: bridge0.i2c                # or i2c1, or e2b_sam.i2c, or remote0.i2c
```

Labels inside an instance are scoped as `sam.exp`, `sam.adc_a`, and so on.
Signal names are prefixed the same way (`sam.h2a_diff_press_Pa`) unless the
component declares `export_signals: bare`. Parameters are typed, so passing
an SPI port where `bus: {interface: i2c}` is expected is a build error.

### Overlays

Overlays are explicit, ordered operations on labelled nodes. There is no
implicit deep merge.

```yaml
overlays:
  - set:    {node: i2c1, rate: 400 kHz}
  - delete: {node: oled}                 # dependants must also be deleted,
                                         # or the check fails
  - replace:
      node: sam.baro
      with: {compatible: st/lps22df, bus: $bus @ 0x5c}
  - set:    {signal: sam.h2a_diff_press_Pa, filter: {ewma: {alpha: 1/8}}}
```

`set` refuses keys that the node's binding does not declare. `delete` of a
node that is still referenced is an error that names every remaining
reference. Each overlay records its location, so the elaborated model can
report "defined at X, modified at Y".

### Presence and variants

ioconfig had three overlapping mechanisms: `disable`, board-version filters
and runtime instance variants. They become one predicate, `when:`, over two
kinds of variable:

- **Build-time selectors** (`board_rev`, Meson `features`). A false predicate
  removes the node from the model entirely.
- **Runtime variants** (for example an instance-ID strap read at boot).
  The node is compiled in, and its presence is decided at init.

```yaml
variables:
  board_rev: {kind: build, values: [a, b, c]}
  zone:      {kind: runtime, values: [north, south], source: board.strap}

devices:
  heater_dac:
    compatible: microchip/mcp4728
    bus: i2c2 @ 0x60
    when: board_rev >= b and zone == north
```

Presence propagates along the graph. A node is present only if its own
predicate holds and every *required* consumed port's provider is present. The
checker computes each node's effective predicate and reports it. A signal
whose source can be absent must be declared `optional: true`, otherwise the
build fails. This makes "this signal may disappear on rev A" a visible
decision.

## Bindings

A binding is the single source of truth for a node type. Every tool reads it,
so nothing has to hard-code per-driver knowledge again.

A binding is YAML embedded in a block comment in the C++ header it
describes, so a driver and its binding cannot drift apart or be found in
different places:

- **Marker.** The block opens with a line that is exactly
  `/* daveos-io-binding/1`, which is both the marker and the format version.
  The YAML follows at column 1, and `*/` closes the block on its own line.
- **Formatting guards.** The block must sit between `// clang-format off` and
  `// clang-format on`. The repository's Google-based style reflows long
  comment lines, which would corrupt the YAML. The checker rejects a block
  without the guards, and a test confirms that clang-format leaves guarded
  blocks unchanged.
- **Several per header.** A header may hold several bindings;
  `platform/stm32/bus/driver.h` holds both `st/stm32-i2c` and `st/stm32-spi`.
- **Derived header.** `driver.header` defaults to the containing header's
  include path: relative to `lib/` for libraries, otherwise to the
  repository root.
- **Errors use header line numbers.** Diagnostics point at the header's own
  lines.

A `constexpr` string was considered instead of a comment. It adds escaping
and gives the generator nothing: the checker is Python and cannot evaluate
C++.

```cpp
// lib/drivers/sc18is604.h
#pragma once

// clang-format off
/* daveos-io-binding/1
compatible: nxp/sc18is604
description: SPI to I2C bridge with 6 GPIO
driver:
  type: daveos::drivers::Sc18is604        # C++ type the generator instantiates
  dependency: daveos-drivers              # Meson dependency name

properties:
  i2c_rate: {type: frequency, enum: [369 kHz, 197 kHz, 100 kHz, 7.2 kHz], default: 100 kHz}

consumes:
  bus:
    interface: spi
    attachment: {mode: {enum: [0, 3]}, rate: {max: 1.2 MHz}}   # narrows the interface's fields
  reset:                                  # active low; polarity is the driver's business
    interface: gpio-out
    optional: true
    without: [hardware_reset]
    requires: {line: immediate}
  irq:
    interface: gpio-in
    optional: true
    without: [irq_completion]             # falls back to polling the status register

provides:
  i2c:
    interface: i2c
    capabilities:
      rate: $i2c_rate
      max_write: 96 bytes
      max_read: 96 bytes
      repeated_start: write_then_read_only   # no read-then-write, no >2 phases
      probe: true
      completion: interrupt                  # completes from SPI IRQ chain
      latency_per_transaction: 150 us        # at 100 kHz
      latency_per_byte: 95 us
  gpio:
    interface: gpio
    count: 6
    capabilities: {line: deferred, switchable: true, open_drain: true}  # each access is a bus transaction
*/
// clang-format on
```

```cpp
// lib/drivers/mcp3425.h
#pragma once

// clang-format off
/* daveos-io-binding/1
compatible: microchip/mcp3425
driver: {type: daveos::drivers::Mcp3425}
properties:
  gain:       {type: int, enum: [1, 2, 4, 8], default: 1}
  resolution: {type: int, enum: [12, 14, 16], default: 16}
consumes:
  bus:
    interface: i2c
    attachment: {address: {min: 0x68, max: 0x6f}}
    requires: {max_rate: 400 kHz, max_write: 1 byte, max_read: 3 bytes}
provides:
  ch:
    interface: analog-in
    count: 1
    capabilities:
      bits: $resolution
      signed: true
      full_scale: 2.048 V / $gain
      conversion_time: 1 / (240 Hz * 2^(16 - $resolution) / 4)   # informational, feeds the planner
*/
// clang-format on
```

Interface definitions live in `lib/io/interfaces.yaml`. Each one states
its attachment schema, its capability vocabulary, and how a consumer's
`requires` is checked against a provider's `capabilities`. For example
`max_write` is a numeric `<=`, and `repeated_start` is an ordered enum
`none < write_then_read_only < full`.

The schema of bindings themselves is checked by a JSON Schema
(`lib/io/schema/binding.schema.json`). Bindings are code: a change to one is
reviewed and tested like a driver change.

## Static checking

The checker (`tools/daveos_io/`) runs at Meson configure/build time. Its errors are
compiler-style: `app.io.yaml:41:9: error: ...` followed by notes pointing at
related locations. It runs in this order, and each stage only runs if the
previous one passed:

1. **Parse.** Strict YAML, known top-level keys, no anchors or duplicates.
2. **Schema.** Every node property is checked against its binding: type, unit
   dimension, range, enum, and required/optional. Unknown properties are
   errors.
3. **Resolve.** Includes, component instantiation, overlays, label scoping,
   and evaluation of expressions and `when:` predicates. The output is the IR:
   a fully explicit node and signal graph in which every value carries a
   source location.
4. **Typing.** Each consumed port must be connected to a provided port of the
   same interface kind. Attachment fields are validated by the interface
   schema (for example a 7-bit I2C address in 0x08 to 0x77, as in the HAL).
5. **Graph.** Each edge points from a **consumer to the provider it
   depends on** (`adc0 → i2c1`, `sam.exp → bridge0 → spi1`). The graph must
   be acyclic: bridge chains are fine, but a bridge that is ultimately its
   own transport is not. Every node must reach a platform root by following
   edges.

   **Init order is provider-first.** A node appears only after every
   provider it consumes, *including optional ports that are connected*.
   Among nodes whose providers are all placed, the order is declaration
   order. That gives a deterministic, stable order, so an unrelated node
   (`adc0`) may come before a bridge (`bridge0`). The only requirement is
   that each bridge precedes its own consumers. The same order is used for
   C++ member declaration, `init()`, and the first tick. Deinit and shutdown
   use the reverse order.
6. **Capabilities.** For every edge, the consumer's `requires` must be
   satisfied by the provider's `capabilities`, using the interface's
   comparison rules. Size limits use two binding fields:
   - `requires.max_write`/`max_read` is the largest single action the driver
     issues and cannot split. The provider must satisfy `>=`.
   - `chunk: {write: {min: N}}` declares that the driver splits larger
     payloads itself, adapting to `Device::capabilities()` at runtime. Any
     unit of at least N bytes works. The provider must satisfy
     `max_write >= N`, and the driver must not exceed the provider's runtime
     value.

   Example: an SSD1306 that sends 1025-byte page writes on a bridge with
   `max_write: 96 bytes` is an error, unless its binding declares
   `chunk: {write: {min: 17}}` (one control byte plus a 16-byte segment).
7. **Resources and attachment multiplicity.** Each interface declares, in
   `lib/io/interfaces.yaml`, how many consumers one provided port admits:

   | Multiplicity | Interfaces | Rule |
   | --- | --- | --- |
   | `multi_drop` | `i2c`, `spi`, `net::Datagram` | Any number of consumers, each with a distinct attachment key (I2C address span, SPI chip select, UDP port). |
   | `exclusive` | `gpio-out`, `gpio` (bidirectional), `analog-out`, `quantity` outputs, `configurable` channels | Exactly one consumer: a device, *or* one `out`/`inout` signal, *or* the members of one exclusive group (which count together as one consumer). |
   | `shared_read` | `gpio-in`, `analog-in`, `quantity-in` | Several readers are allowed only when *every* reader declares `shared: true`. A device consumer and a signal may then observe the same channel. The provider samples once and fans out. |

   An I2C attachment occupies an **address span**, not one address. The
   binding declares `address: {range: [lo, hi], span: K}`, where `span`
   defaults to 1. A 24C16-style EEPROM, for example, declares `span: 8`.
   Spans on one bus must not overlap.

   Beyond attachments, exclusive resources must not be claimed twice:
   - MCU pins and peripheral instances, from the MCU resource table;
   - I2C addresses per provided bus, including the device's whole address
     range where a chip uses several addresses;
   - SPI chip-select lines;
   - expander lines;
   - DMA streams and channels, and IRQ vectors.

   Two signals on one output line is an error, which would have caught the
   duplicate `PA9` LEDs in ioconfig.

   **Optional consumed ports.** A binding may mark a consumed port
   `optional: true`.
   - If it is not connected, the generator passes an empty handle, which
     returns `unavailable`. The binding must declare which features become
     unavailable (`without: [irq_wakeup]`), so the report can list them.
   - A connected optional port still orders init (check 5) and still claims
     resources (this check).
   - Presence (check 9) treats a connected optional port whose provider is
     absent the same as an unconnected one. The consumer stays present and
     runs without that feature, instead of becoming absent.
8. **Line timing classes.** A consumer that declares `line: immediate` (a
   SPI CS, the pins of a bit-banged I2C, a reset pulse with a timing
   requirement) cannot be connected to a provider whose lines are `deferred`
   (expander pins behind a bus). This is the formal version of "you can't put
   a chip select on an I2C expander", which ioconfig could only discover at
   runtime.
9. **Presence.** Effective predicates are computed. Every non-optional signal
   must be present under every variant combination. Overlays may not leave
   dangling references in any combination.
   - **Enumeration.** The checker enumerates all combinations exhaustively,
     with no sampling or heuristics. The product of the variables' value
     counts is capped at 4,096. A larger space is a build error naming the
     variables, not a partial check. Runtime variables only enumerate within
     the build combination being built.
   - **Groups and modes.** Every member of an exclusive group binds to the
     same channel. `initial:` names a member, and the group is present
     exactly when that channel is. An `inout` signal's `initial:` must be
     one of its `modes:`, and the provider must declare `switchable: true`
     for every direction listed.
   - **Runtime variants are latched.** `io::Runtime` reads each runtime
     variable once, during `init()`, before any node initializes. The value
     then holds until reset. A change in the strap or source at runtime is
     not observed: presence never changes after init, and nodes never move
     between `absent` and present. A read that fails, or a value outside the
     declared set, makes `init()` fail with a named error. The runtime never
     guesses a default. Applications that need to react to a changed variant
     must reset.
10. **Units and conversions.** Each signal's conversion pipeline must type-check
    dimensionally: channel output unit, then each stage's input and output, then
    the signal's declared `unit`. Arguments are checked against the conversion
    library's signatures.
11. **Sampling budget.** For each *serialization domain* (see
    [bridges](#serialization-domains)), the checker sums the declared sample
    rates times each transaction's estimated cost, using the provider's
    `latency` capability. It warns above 50% and fails above 80% of the
    domain's time. This replaces `ADS7138_DIRECT_TASK`-style per-target rate
    hacks with a visible calculation, and the report shows the numbers.
12. **Identity.** Stable IDs are compared against `io.lock` (see below).

Each rule has unit tests: a good description that passes and a minimal bad one
that fails with the expected message. They live under `tests/io_check/`.

### Stable identity

Every node and signal has a **path** (`sam.h2a_diff_press_Pa`) and an
**ID** (`u16`). IDs are allocated on first appearance and recorded in
`io.lock`:

```yaml
# io.lock: generated by `io-check --update-lock`, committed
signals:
  board_temp_C: 1
  sam.h2a_diff_press_Pa: 2
retired: [7, 9]          # never reused
```

The rules:

- A build fails if a present node or signal has no lock entry, unless
  `--update-lock` is passed. CI never passes it, so additions and renames
  always arrive as a reviewed lock diff.
- IDs are never reused: removing an entry by hand means adding its ID to
  `retired`.
- A locked path that is absent from a build is **not** an error. One lock
  serves every build variant, such as both boards, and a node may exist on
  only one of them. (An earlier draft made this an error; that would fail
  every single-board build.)
- Wire protocols, telemetry, logs and `io.json` use IDs, so adding a signal
  never renumbers others. Renames need an explicit `renamed_from:`, which
  keeps the ID.

The C++ enum order is declaration order. Nothing on the wire depends on it.

## Runtime: interfaces and providers

### Starting point

The new layer starts from these pieces, which exist at `3e3bf7f`:

| Exists today | Where | Role in this design |
| --- | --- | --- |
| `hal::Device<Action>`, `Callback`, `Result`, `Completion` | `lib/hal/transaction.hpp` | Kept unchanged as the driver-facing transport handle |
| `hal::Controller<Backend, Timing, Critical, N>` | `lib/hal/controller.hpp` | Kept as the MCU I2C/SPI provider |
| `hal::Registry`, `hal::BusRegistry` | `lib/hal/registry.hpp` | Replaced by generated wiring and `io::Runtime` init, then removed (no backward compatibility; see the plan's decision P4) |
| `hal::I2cModule<Event, Buses...>` (`i2c scan/reset/stats`) | `lib/hal/adapters/i2c_module.hpp` | Replaced by `io scan/reset/stats`, then removed at the end of phase 3 |
| Task-time bus lease (`acquire`/`release`) | `examples/stm32_console/i2c_probe.hpp` (`app::I2cBus`) | Generalized into domain leases |
| STM32 I2C/SPI backends, `I2cRecoveryPins`, `PinIdentity`, `pend()` | `platform/stm32/bus/driver.h`, `platform/stm32h5/bus.h`, `platform/stm32h7/bus.h` | MCU providers; the recovery pins become `gpio::Line` |
| Fake buses and simulated interrupt domain | `platform/fake/bus.hpp`, `platform/detail/synchronized.hpp` | Host providers and the host `CompletionRelay` |
| `drivers::Mcp3425`, `drivers::Ssd1306` + `Ssd1306Module` | `lib/drivers/` | First bound drivers |
| F5 composition (Meson feature entries, `Components`) | `examples/stm32_console/meson.build`, `composition.hpp.in` | Target for generated member declarations |

Everything else in this document is new: the description language and
checker, `gpio::Line`/`gpio::Pin`, channel interfaces, `io::Runtime`,
`io::CompletionRelay`, readiness, bridges, the remote-bus protocol and the
signal layer.

### Reusing the existing HAL handles

The existing `hal::Device<Action>` is already the right seam. It is a copyable
`{void* owner, size_t index, const Operations*}` handle, and its `start()`
admission, borrowed-buffer, exactly-once completion and no-queue contract are
already specified and tested. This design **keeps `hal::i2c::Device` and
`hal::spi::Device` as the driver-facing handle**, unchanged. It is the
function-pointer, runtime-swappable boundary that F3 calls for.

Drivers such as `drivers::Mcp3425` therefore need no change. What changes is
who implements `Device::Operations`:

| Provider | Implements `i2c::Device::Operations` by |
| --- | --- |
| `hal::Controller<stm32h5::I2cBus, ...>` | Existing MCU path, IRQ-driven (unchanged). |
| `drivers::BitBangI2c<Lines...>` | A timer-driven `StateMachine` toggling two immediate open-drain lines. |
| `drivers::Sc18is604` | Translating each action list into SPI transactions on its consumed `spi::Device`. |
| `drivers::Ad330x` (E2B) | Encoding FIFO_WRITE frames on a consumed `net::L2Endpoint`. |
| `drivers::RemoteI2c` | Encoding the [DaveOS remote-bus protocol](#daveos-remote-bus-protocol) on a consumed `net::Datagram`. |
| `platform::fake::I2cScript` | Scripted host tests (exists today as `platform/fake/bus.hpp`). |

The registry-time address table also stays. Each provider is templated on the
number of attached devices `N`, receives `std::array<Config, N>` from the
generator, and keeps per-device statistics. The checker has already rejected
duplicate addresses. The runtime check remains as a cheap backstop.

### Small additions to the transport contract

1. **Completion context: unchanged.** The HAL contract stays exactly as
   [specified](../spec/platforms.md#completion-contract): the callback runs
   in interrupt context, in the serialized interrupt domain shared with the
   HAL timer, and may chain the next `start()`. Every provider must satisfy
   that contract, including bridges whose upstream completes elsewhere.
   - A bridge whose upstream completes in that interrupt domain (the
     SC18IS604 from the SPI IRQ, bit-banged I2C from the timer IRQ) completes
     downstream directly from the upstream callback.
   - A bridge whose upstream completes in **task context** (the remote bridge,
     whose replies arrive from the network task) must **hand off before
     completing**. It publishes the result into an `io::CompletionRelay` slot
     and pends the relay's interrupt. The downstream callback then runs from
     that interrupt handler.
   - On STM32 the relay is one otherwise-unused NVIC vector at the same
     priority as TIM2 and the bus IRQs. `NVIC_SetPendingIRQ` is the mechanism
     the bus backends' `pend()` already uses. On host and fake platforms it is
     a simulated interrupt in the existing serialized domain
     (`platform/detail/synchronized.hpp`).
   - One relay serves every task-context bridge. Each bridge owns its own
     slot, so there is no queue. A slot holds at most one result, because a
     provider has at most one transaction in flight.

   Consumers therefore keep a single rule: callbacks are interrupt context.
   Bindings still record each provider's *upstream* context, for latency
   diagnostics only.
2. **Capabilities query.** `Device::capabilities()` returns a `constexpr`
   struct (max write/read, repeated-start class, latency estimate). Drivers
   rarely need it because the checker has already matched requirements, but
   generic tools need it, for example `i2c scan` chunking or a console
   `io tree`.
3. **Deadlines.** The rules below make one deadline cover one whole
   transaction, owned by the provider the driver called:
   - **What it covers.** A transaction's deadline is end-to-end: from
     acceptance by `start()` until the downstream completion is delivered. It
     covers all transport hops, bridge steps and device time. There is exactly
     one deadline per downstream transaction.
   - **Who computes it.** The provider whose `start()` the driver called (the
     *top provider*), once, at acceptance:
     `deadline = now + budget + overhead(actions)`.
     - `budget` is the driver's explicit timeout, or the HAL's existing
       automatic estimate (the pauses plus `max(10 ms, 4 × wire time + 1 ms)`)
       when none is given.
     - `overhead(actions)` is a **static** function of the action list and
       the provider's declared `latency` capability: per-transaction plus
       per-byte cost, summed down the bridge chain. For an MCU controller it
       is zero, so existing behavior is unchanged.

     The provider never tries to measure how much of the budget the device
     used. The driver states how long it is willing to wait for the device,
     and the provider adds a fixed allowance for the path it knows it adds.
   - **Who enforces it.** Only the top provider enforces the downstream
     deadline. A bridge gives each upstream sub-transaction its own deadline,
     no later than the remaining downstream deadline.
   - **At expiry.**
     - The bridge completes downstream with `timeout` as soon as no borrowed
       downstream buffer is in use. Bridges stage payloads in their own
       buffers, so that is immediate.
     - The bridge stays `busy` until the upstream has also released its
       staging buffers. Late upstream replies are discarded by sequence
       number.
     - If writes may have reached the device, the status is `uncertain`
       instead of `timeout` (see below).
   - **What it replaces.** This removes the E2B "raise every timeout to
     100 ms" floor. Driver timeouts remain device-time budgets, and the
     transport allowance becomes explicit, static and checkable (it is the
     same `latency` data that check 11 uses).
4. **New status values.** `unavailable` (provider not ready, or a link is
   down) and `uncertain` (a write may or may not have reached the device, for
   example a remote link lost after send). Drivers must not blindly replay a
   transaction that completed with `uncertain`.

### GPIO: two line classes

DaveOS has no GPIO abstraction today. The new one must handle MCU pins
(cheap, synchronous, ISR-safe) and expander pins (each access is a bus
transaction) without hiding that difference.

- **`gpio::Line` (immediate):** only MCU pins and similar memory-mapped
  sources provide it. SPI chip selects, bit-banged buses and recovery pins
  require immediate lines. The STM32 backends' existing `PinIdentity` and
  `I2cRecoveryPins` hooks become implementations of this interface.

  | Operation | Contexts | Guarantee |
  | --- | --- | --- |
  | `set(Level)`, `release()` (open drain) | Task and interrupt | One atomic register write (STM32 `BSRR`); no read-modify-write, no lock, no wait. Safe against concurrent `set` of *other* lines on the same port. |
  | `get() -> Level` | Task and interrupt | One register read (`IDR`); no debouncing or filtering. |
  | `configure(Mode)` | **Task context only**, with no transaction using the line | May read-modify-write mode, pull and AF registers inside a short critical section. Not callable from interrupts. |

  Here *bounded cost* means a fixed number of register accesses that never
  wait on hardware state. Anything that needs timing, such as a pulse width,
  a bus-clear clock or a bit-bang half period, is sequenced by the
  *consumer's* state machine with timer callbacks, exactly as the existing
  I2C bus-clear recovery is (at least 5 µs phases, timer steps at least
  10 µs apart). The line itself never delays.

  A line is exclusively owned by one consumer (check 7), so two consumers
  never race on one line. A consumer that switches a line between modes, as
  I2C recovery switches from alternate function to open-drain GPIO, does so
  only from task context and only while it holds that line's peripheral
  quiesced. This matches the current `I2cRecoveryPins` `enter`/`exit`
  hooks.
- **`gpio::Pin` (deferred):** a latched shadow model.
  - `write(Level)` records the request and returns at once; the provider's
    task flushes it. The flush coalesces several pins on one expander into a
    single transaction, which replaces `hal_gpio_write_bool3` special-casing
    with a generic `gpio::Group` write.
  - `read()` returns the last sampled level with its timestamp and status.
  - `pending()` and `committed_generation()` let a consumer wait until a write
    has reached hardware.
  - `request_direction(Direction, optional<Level>)` is the deferred
    direction change that `inout` signals use. It is offered only by
    providers whose binding declares `switchable: true`. An immediate
    `gpio::Line` implements the same request with its task-context
    `configure()`, writing the level before enabling the output driver.
  - After provider recovery, the provider re-applies the last **commanded**
    state, not the default (fixing the ioconfig TODOs in `nca9555_gpio.c` and
    `sc18is604_gpio.c`). It never chooses a "safe" value on its own; that is
    [application policy](#output-safety-is-application-policy).

  Every immediate line can also be used as a deferred pin through a trivial
  adapter. The reverse is forbidden by check 8.

### Analog and quantity channels

- **`analog::In`** produces a raw code plus channel metadata: bits,
  signedness, full-scale voltage (from the binding and properties), and the
  sample timestamp and status. The provider's tick does the sampling; reads
  return the latest sample. Conversion to volts uses the metadata, so the
  three parallel `switch (input_type)` blocks in ioconfig's `analog_util.c`
  have no equivalent here.
- **`analog::Out`** accepts a code or a fraction of full scale, with deferred
  semantics like `gpio::Pin`.
- **`quantity::In<Unit>`** is for sensors that report engineering units
  themselves (HDC3020 humidity and temperature, LPS22 pressure). The signal
  layer skips the raw-to-volts stage for these.
- Further kinds as needed: `counter::In`, `frequency::In`, `pwm::Out`. Each
  is one entry in `interfaces.yaml` and one small C++ interface.

All channel handles follow the same pattern as `hal::Device`: a copyable
`{owner, index, ops}` value with function-pointer dispatch. That keeps
drivers swappable without virtual functions and matches F3's rule.

### Driver shape

Drivers keep the recommended `request / tick / result / reset` shape. Two
small additions make them composable by generated code:

```cpp
// Every node type: passive constructor taking its consumed ports and its
// generated, constexpr configuration. No hardware access in the constructor.
class Mcp3425 {
 public:
  struct Config { std::uint8_t gain = 1; std::uint8_t resolution = 16; };
  Mcp3425(hal::i2c::Device bus, const Config& config);

  // Lifecycle, called by io::Runtime in graph order (see below).
  io::Readiness readiness() const;
  void tick(core::Instant now);                 // advances its StateMachine

  // Provided ports, as handles; usable before init (passive).
  io::analog::In ch(std::size_t index = 0);
};
```

Generated code only constructs and wires drivers; it never calls driver
internals. A driver that is not yet ported can be wrapped by a thin adapter.

## Runtime: bridges

A bridge is a driver that consumes a transport and provides another one. The
design must cover four bridge kinds, each validated against a real case:

| Bridge | Consumes | Provides | Notes |
| --- | --- | --- | --- |
| Bit-banged I2C | 2 × `gpio::Line` (immediate, open-drain), a timer | `i2c` | Runs in timer callbacks, like the existing bus-clear sequence. Completion context: timer IRQ. |
| SC18IS604 | `spi`, optional reset/IRQ lines | `i2c`, 6 × `gpio::Pin` | Multi-step sequence per I2C transaction: write buffer, trigger, poll or IRQ, read status, read buffer. |
| AD330x E2B | `net::L2Endpoint` (EtherType 0xAAC5) | `i2c`, *or* `analog::In` set (SMC mode) | Must synthesize NACK detection from status registers and reconfigure after node power loss. |
| DaveOS remote bus | `net::Datagram` (UDP) | `i2c`, `spi`, `gpio::Pin` | Our own protocol for reaching another DaveOS board's buses. |

**Plan versus validation case.** Only bit-banged I2C and the DaveOS remote bus
are planned for implementation. The SC18IS604 and AD330x rows are
**design-validation cases**: the abstractions must be able to express them,
using the g2 and FERN experience. They are not scheduled, and the FERN lab
setup is not used. Hardware validation of bridging uses the local two-board
setup described under [the remote-bus protocol](#daveos-remote-bus-protocol).

### Translation model

A bridge provider owns one `core::StateMachine` per in-flight transaction (in
practice one, since providers do not queue). A typical sequence:

1. `start()` validates the action list against the bridge's capabilities,
   claims the bridge (or returns `busy`), copies addressing and arms the
   deadline. It never blocks.
2. The state machine issues upstream transactions. Each upstream completion
   callback advances it: synchronously in the callback for IRQ-chained
   bridges like the SC18IS604, or by scheduling the bridge's task when the
   next step needs task context or a delay.
3. Bridge-specific semantics are resolved inside the bridge:
   - E2B: snapshot `NUM_TRANS`, send, poll status until the count advances,
     then map NACK bits.
   - SC18IS604: read I2C status and distinguish device NACK from bridge
     failure.
   - Remote: wait for the matching reply sequence.
4. Exactly one downstream completion is delivered, with the original borrowed
   action span, once no borrowed downstream buffer is in use. It is delivered
   in the HAL interrupt domain: directly, if the last upstream step completed
   there, or otherwise through `io::CompletionRelay` (see
   [completion context](#small-additions-to-the-transport-contract)).

The F3 rule "completion is the release point" applies at every level. A bridge
never completes downstream while an upstream transaction still holds a buffer
the downstream caller lent it. The E2B and SC18IS604 bridges stage payloads in
their own buffers, sized by their `max_write`/`max_read` capabilities. The
remote bridge serializes into its own datagram buffer.

### Serialization domains

FERN found that a lock is needed per bridge, not per bus peripheral: with
several tasks sampling, a transaction slipped in between steps makes the
node's status belong to someone else. The model makes this explicit.

- Every provider belongs to a **serialization domain**. An MCU controller is
  its own domain. A bridge's provided bus is a domain whose operations each
  hold the bridge's upstream attachment for their whole multi-step sequence.
  The bridge does this internally, using an upstream **lease**.
- **Leases** generalize the existing `I2cBus::acquire/release`. A lease is a
  task-time claim on a domain that spans a *sequence* of transactions, for
  example a conversion wait or a scan. While a lease is held, `start()` from
  any other holder returns `busy`. The domain is computed by the checker. A
  driver asks for `device.lease()` and gets the right domain without knowing
  whether it is bridged.
- The sampling-budget check (rule 11) works per domain, which is exactly the
  resource that bridges make scarce.

### Remote autonomous sampling

The AD3301's SMC runs a stored I2C transaction table and pushes results
upstream. It cannot coexist with request/response I2C on the same node,
because the transaction counter and FIFO cannot be shared. The model handles
this as an **alternative set of provided ports**:

```yaml
provides:
  one_of:
    - i2c:      {interface: i2c, capabilities: {max_write: 32 bytes}}
    - sampled:  {interface: analog-in, count: dynamic, mode: offloaded}
```

In `sampled` mode, the downstream chip drivers do not run on the MCU. Their
bindings declare an `offload` recipe: the transaction list and the decoding of
the result bytes. The bridge programs the node with that recipe, and the
signals bind to `e2b_sam.sampled.N`. Choosing a mode is a build-time
choice. This is an extension point only; nothing in phases 1 to 4 depends on
it.

### DaveOS remote-bus protocol

This is a small request/response protocol over UDP. One DaveOS board runs
`io::RemoteBusServer`, which exposes some of its provided ports, listed in its
description. Another board (or a host tool) uses `drivers::RemoteI2c`,
`RemoteSpi` or `RemoteGpio` as providers.

- **Frame:** `version u8 | kind u8 | flags u8 | session u16 | seq u16 | port u16 |
  op u8 | len u16 | payload | trailer_len u8 | trailer`, then CRC32 (in
  addition to the UDP checksum).
- **Operations:** `xfer` (an encoded action list: phase kinds, lengths, write
  bytes), `probe`, `reset`, `gpio_write`, `gpio_read`, `describe` (returns the
  served ports and their capabilities, so the client can check them against
  its own description at link-up).
- **Ordering and failure:**
  - One outstanding request per port, and each request is idempotency-tagged
    by `seq`. The server keeps the last reply per port and resends it for a
    duplicate `seq`, so retransmission never replays a write.
  - Client timeouts produce `timeout` if nothing was acknowledged, or
    `uncertain` if a send succeeded but no reply arrived.
  - A `session` change (server reboot) makes the provider `unavailable`, which
    bumps the generation so consumers re-initialize.
- **Security: out of scope (decided).** No authentication, encryption or
  replay protection is designed here. Two placeholders keep it possible
  without a format break:
  - **In the frame:** `flags` bit 0 (`trailer_is_auth`) and the `trailer`
    are reserved. Version 1 always sends `flags = 0` and `trailer_len = 0`.
    Receivers reject nonzero values with an `unsupported` reply, never by
    silently ignoring them. A later version could carry a MAC or tag in the
    trailer.
  - **In the graph:** the remote bridge *consumes* a `net::Datagram` port.
    It does not open sockets itself. A future secured transport is just
    another node providing `net::Datagram` (for example `secure-datagram`
    consuming a plain UDP endpoint), inserted between the bridge and lwIP.
    It needs no changes to the bridge, drivers or signals.

**Hardware setup.** The local fixture is a NUCLEO-H563ZI and a
NUCLEO-H755ZI-Q on the same Ethernet LAN; see [the fixture](#two-board-fixture).
Each board already has a real I2C device:

- the H563 has the MCP3425 on I2C1;
- the H755 has the SSD1306 on I2C1.

So both directions can be tested:

- The H563 runs `RemoteBusServer`. The H755 reaches the MCP3425 through
  `RemoteI2c` and runs the same MCP3425 driver and checks as the direct-bus
  HIL case, so the direct and remote results can be compared.
- The H755 serves its SSD1306 to the H563. A 1 KiB page write exercises
  larger transfers and checks `max_write` handling.

The HIL harness needs a two-board configuration. Today `tests/hil/h563.toml`
and `h755.toml` each describe a single board. Board addresses come from DHCP,
so the harness must read them from each board's `net status` and never
hard-code them.

Host tests use the same protocol through a loopback, with a host process as
the remote end.

## Runtime: lifecycle, readiness and recovery

### Readiness

Every node exposes `io::Readiness`:

```cpp
enum class Health : std::uint8_t { absent, down, initializing, ready, degraded, faulted };
struct Readiness { Health health; std::uint32_t generation; };
```

- `generation` increments every time the node becomes `ready`.
- A consumer records the generations of its required providers when it
  initializes. If any of them changes, or a provider leaves `ready`, the
  consumer drops to `down` and re-initializes once the providers are back.
  This one rule replaces `spi2c_reinit.c`'s hard-coded step list, the
  E2B "untried" hack and the app-level `nca9555_gpio_init()` retry.
- `absent` covers runtime-variant presence. A node whose predicate is false
  becomes `absent`, its handles return `unavailable`, and its dependants are
  `absent` too.

### io::Runtime module

The generated composition includes one `io::Runtime` scheduler module, a
normal DaveOS module with an instance name (default `io`). It is responsible
for:

- `init()`: latching runtime variants, then initializing nodes in
  provider-first order (check 5). This is all passive configuration; no hardware transfer
  happens during module init, consistent with the existing I2C module.
- A periodic task that ticks each node's state machine in graph order. The
  tick rate is generated from the fastest requirement, and nodes that need a
  faster response can schedule their own task.
- Propagating readiness and generations.
- Commands, one set for every board:
  - `io tree`: graph, health and generation;
  - `io stats [node]`;
  - `io read <signal>`, `io write <signal> <value>`;
  - `io scan <i2c-port>`: works on any provider, including bridged and remote
    buses, and generalizes `hal::I2cModule`;
  - `io reset <node>`.

The scheduler sees no dynamic registration: node types and counts are fixed,
and the module's tick list is a generated `constexpr` table.

### Recovery

Recovery policy lives with the node that owns the resource.

- An MCU I2C controller uses its existing bus-clear `reset()`.
- A bridge's `reset()` pulses its reset line (if the description supplied
  one), reconfigures the chip, and bumps its generation.
- A remote bridge re-handshakes `describe`.

`io::Runtime` triggers recovery on repeated failures, using a per-node policy
from the description (`recovery: {after_failures: 3, backoff: 100 ms..5 s}`),
or on command. Consistent with the HAL, nothing ever silently replays an
interrupted transaction.

These rules keep recovery consistent across providers:

- **Failure attribution.** A completion status is charged to the node whose
  layer produced it. `nack` and `response_mismatch` are *device* failures:
  they count against the consumer, not the bus. `timeout`, `hardware_error`,
  `faulted`, `unavailable` and `uncertain` are charged to the top provider.
  A bridge that can tell an upstream failure from a device failure (as the
  SC18IS604 does) reports it as `unavailable` from its own side, so the
  failure is charged to the right layer. `after_failures` counts
  consecutive failures per node, and any success resets the count.
- **One recovery at a time per chain.** Recovering a node first drives its
  consumers to `down`, waiting for each to finish or abandon its in-flight
  transaction through normal completion. Only then does it call `reset()`.
  If a node and one of its upstream providers both qualify for recovery,
  the upstream one wins, and the node is reconsidered after the provider's
  generation changes.
- **Ownership.** `reset()` is only called by `io::Runtime`, or by the
  `io reset` command routed through it. Drivers never reset their
  providers.

## Runtime: the signal layer

Signals are the only things application code normally touches. They are
strictly above the device layer: a signal names a channel, and no device can
name a signal.

### Declaration

```yaml
signals:
  board_temp_C:
    from: adc0.ch.0                      # analog::In
    unit: degC
    convert:
      - divider: {r_top: 10 kohm, r_bottom: unknown, v_ref: 3.3 V}  # volts -> ohms
      - ntc_beta: {r0: 10 kohm, t0: 25 degC, beta: 3950 K}
    filter: {ewma: {alpha: 1/16, max_step: 5 degC}}
    sample: {period: 100 ms}
    range: [-40 degC, 125 degC]           # out of range sets status, not clamped

  heater_on:
    to: exp0.gpio.3                      # gpio::Pin (deferred)
    kind: bool                            # native type bool, via polarity
    active: low                           # true drives the line low

  door_switch:
    from: mcu.PC13                        # gpio::Line
    kind: level                           # native type gpio::Level, no polarity

  adc_raw_ch2:
    from: adc_a.ch.2
    kind: uint                            # native: raw code, exactly as sampled

  valve_pct:
    to: dac0.ch.1
    unit: percent
    convert:
      - linear: {gain: (1.7288 V - 0.4 V) / 100 percent, offset: 0.4 V}
    limit: [0 percent, 100 percent]
    readback: true                        # provider can report the actual output

  sense_bus:
    at: mcu.PB2                           # gpio::Line, direction inout
    kind: level
    modes: [in, out]
    initial: in                           # mode at init; no output value implied

# One configurable channel, two functions: separate signals, one exclusive group.
  ch0_volts:
    from: aio0.ch.0                      # aio0 provides a `configurable` channel
    function: analog-in
    unit: V
  ch0_current:
    to: aio0.ch.0
    function: analog-out
    unit: mA

groups:
  ch0_function:
    exclusive: [ch0_volts, ch0_current]
    initial: ch0_volts
```

### Direction and mode

All signals share **one namespace**: one declaration map, one ID space in
`io.lock`, one descriptor table and one set of tools. A signal's
**direction** is fixed in the description and encoded in its C++ handle
type. Only `inout` signals have a **mode** that changes at runtime.

| Direction | Declared by | Handle | `read()` returns | `write()` |
| --- | --- | --- | --- | --- |
| `in` | `from:` | `InputRef<T>` | Sampled value | Does not compile |
| `out` | `to:` | `OutputRef<T>` | Last *confirmed* write | Yes |
| `inout` | `at:` plus `modes:` | `InoutRef<T>` | Sampled value in `in` mode, last confirmed write in `out` mode | Only in `out` mode; otherwise `wrong_mode` |

An explicit `direction:` key is allowed, but it must agree with
`from:`/`to:`/`at:`. Every signal is readable; only `out` and `inout`
signals are writable. Device-layer lines consumed by drivers (chip selects,
resets) are not signals and are unaffected by any of this.

**Mode rules for `inout` signals:**

- **Declared modes only.** `modes:` lists the allowed modes and `initial:`
  selects the mode at init. The checker verifies that the provider supports
  switching direction at runtime (`directions: [in, out]` with
  `switchable: true` in its binding).
- **One native kind across modes.** A mode change never changes the
  signal's `kind`, unit or conversion pipeline, so D2's "one exact native
  kind" still holds. A conversion used by an `inout` quantity must therefore
  be invertible (see readback below).
- **Mode changes are requests.**
  - `set_mode(ref, Mode::in)` and `set_mode(ref, Mode::out, value)` are
    called from task context. Switching to `out` *requires* the output
    value. There is no implicit or default drive level; choosing one is
    application policy (D5).
  - They return `ok` when accepted, `busy` while a previous mode change is
    still pending, `invalid_argument` for an undeclared mode, or
    `unavailable`.
  - The provider applies the change like a deferred write, and `pending()`
    reports it. `mode(ref)` returns `{commanded, confirmed}`.
- **Glitch-free ordering.** On a switch to `out`, the provider writes the
  output value before enabling the driver. On a switch to `in`, it disables
  the driver first. A provider that cannot guarantee this ordering must
  declare `glitch_free: false`, and the checker reports it.
- **Readings restart on a mode change.** A confirmed mode change clears
  `last`, because a sampled input and a commanded output are different
  facts. Age then starts again from the first reading in the new mode, so no
  reading carries over with a misleading age.
- **Recovery** re-applies the last *commanded* mode and value, just as for
  outputs. The runtime never picks a mode of its own.
- **Telemetry and tools** see `direction` per signal, plus the confirmed
  mode of each `inout` signal as part of its sample.

**Exclusive groups (software-configurable channels).** Some chips let one
channel act as an ADC input, a DAC output or a GPIO. Each function is a
separate signal with its own fixed direction, kind and unit, bound to the
same channel with a `function:`. The signals are placed in a `groups:` entry
with `exclusive:` members:

- At most one member is **active**. `initial:` names the member that is
  active at init. `io.select(group, member)` switches it: from task context,
  deferred, and following the same request and ordering rules as
  `set_mode`. Selecting an output member takes its output value, as
  `set_mode` does.
- An inactive member reads `status = inactive`, keeping its last reading
  (which goes on ageing). Writes to it return `wrong_mode`.
- Group changes clear `last` on the newly active member, as mode changes do.
- The provider's binding declares the functions the channel supports
  (`interface: configurable, functions: [analog-in, analog-out, gpio-in,
  gpio-out]`), and the checker verifies each member's `function:`.

### Readback

`out` and `inout` signals may declare `readback: true` when their provider
declares the `readback` capability. Examples are a GPIO input register
behind a driven pin, a DAC's output-register read, or an expander's
input-port read of an output pin. Readback is a **view**, not a different
signal:

- `io.read_back(ref) -> Sample<T>` returns the *observed* value, sampled on
  the signal's `sample:` period, with the usual `status`/`last`/age rules.
  `read()` keeps returning the confirmed commanded value.
- For `quantity` outputs, readback converts the provider's raw value back
  through the inverse pipeline. Every stage must declare an inverse in
  `lib/io/conversions.yaml`; otherwise only `read_back_raw()` is available,
  and the checker reports that.
- Comparing commanded with observed values (for example a shorted output or
  a stuck valve) is application policy. The layer only reports both.

### Value kinds and views

Every signal has exactly one **native kind**. Its value is stored and
delivered as that kind, without passing through a float.

| `kind:` | Native C++ type | Typical source |
| --- | --- | --- |
| `level` | `gpio::Level` (`low`, `high`) | A GPIO line read or written as an electrical state |
| `bool` | `bool` | A GPIO line with declared polarity (`active: low/high`); logical asserted/deasserted |
| `uint` | `std::uint32_t` | A raw ADC code, a counter, a register field |
| `int` | `std::int32_t` | A signed raw code (for example MCP3425 output) |
| `enum` | A generated `enum class` | Multi-state inputs (selector switches, multi-pin states); values listed in the description |
| `quantity` | `units::Quantity<Dim, float>` | Converted analog values, sensor readings in engineering units |

The kind is inferred where it is unambiguous:

- a GPIO source with `active:` gives `bool`; without it, `level`;
- an `analog::In` source with no `convert:` gives `uint` or `int`, by the
  channel's signedness;
- any `convert:` pipeline gives `quantity`.

An explicit `kind:` that contradicts the source is a check error.

**Views** are additional, read-only representations derived from the native
value. Each is available only where it makes sense, and the checker enforces
this:

| View | Available for | Meaning |
| --- | --- | --- |
| `raw` | Any signal from an `analog::In` | The channel's integer code before conversion (`uint`/`int`) |
| `volts` | `analog::In` sources with full-scale metadata | Pin voltage as `Quantity<Voltage, float>` |
| `float` | `quantity`, and `uint`/`int` signals that declare `scale:` | Unit-bearing float value |
| `level` | `bool` GPIO signals | Electrical level before polarity |
| `readback` | `out`/`inout` signals declaring `readback: true` | Observed output value; see [readback](#readback) |

So a `bool` signal has no float view. A raw `uint` ADC signal has a `raw`
view, plus a `float` view only if the description gives it an explicit
`scale:`.

### C++ API

The generator emits a `constexpr` descriptor table and typed handles. The
handle's template argument is the native type, so typed reads are exact:

```cpp
namespace app::io_signals {
  inline constexpr io::InputRef<units::Celsius> board_temp_C{/*id*/ 1};
  inline constexpr io::OutputRef<bool> heater_on{/*id*/ 2};
  inline constexpr io::InoutRef<gpio::Level> sense_bus{/*id*/ 5};
  inline constexpr io::InputRef<gpio::Level> door_switch{/*id*/ 3};
  inline constexpr io::InputRef<std::uint32_t> adc_raw_ch2{/*id*/ 4};
}

// Application module: native, exact types.
auto t = io.read(io_signals::board_temp_C);   // io::Sample<units::Celsius>
if (t.last && t.last->age < 2s) { use(t.last->value); }  // caller's freshness policy

auto code = io.read(io_signals::adc_raw_ch2); // io::Sample<std::uint32_t>

io.write(io_signals::heater_on, true);        // returns Status; deferred commit
// io.write(io_signals::door_switch, ...);    // compile error: input signal

io.set_mode(io_signals::sense_bus, io::Mode::out, gpio::Level::low);  // value required
auto m = io.mode(io_signals::sense_bus);      // {commanded, confirmed}

// Views: only compile when the descriptor declares that view.
auto v = io.read_volts(io_signals::adc_raw_ch2);   // Sample<units::Volt>
// io.read_float(io_signals::door_switch);         // compile error: no float view
```

```cpp
template <typename T>
struct Reading {
  T value;
  core::Duration age;        // now - time of acquisition, at the moment of read()
};

template <typename T>
struct Sample {
  // Outcome of the most recent acquisition attempt:
  //   ok, device_error, out_of_range, absent, not_attempted, inactive
  SampleStatus status;
  // Most recent *successful* reading. Empty until the first success.
  std::optional<Reading<T>> last;
};
```

**Age, not staleness.** The abstraction exposes age and leaves judgement to
the caller. There is no `stale_after:` property and no `stale` status. Each
consumer decides how old is too old for its own purpose. A control loop, a
display and telemetry may reasonably choose different limits for the same
signal. The rules are:

- **Never read means no age.** A signal that has never been acquired
  successfully has `last == std::nullopt`. No value or age exists to misuse,
  so a never-read signal can no longer masquerade as a reading taken at boot.
  Code must test `last` before using `last->value` or `last->age`.
  `io.age(id) -> std::optional<core::Duration>` is a convenience with the
  same meaning.
- **Last attempt and last good are separate.** `status` reports the most
  recent attempt, while `last` keeps the last good reading. A failing sensor
  therefore shows `status == device_error` with `last` still holding the
  previous value and a growing age. Callers can tell "failing now" from
  "never worked".
  - `not_attempted` means no acquisition has been tried yet, for example
    before the sampling plan's first slot.
  - `absent` means the source is not present in this variant (check 9) or
    is currently unavailable.
- **Out-of-range readings are not good readings.** A converted value outside
  the declared `range:` sets `status = out_of_range` and does not replace
  `last`. The raw and volts views still show the offending acquisition for
  diagnosis.
- **Age is measured from acquisition, not from read.** The timestamp is the
  moment the provider captured the value, using the transaction's completion
  time or the provider's own sample timestamp. It is not when the signal
  layer copied it, and not when the application read it. For autonomous or
  offloaded providers, the provider supplies the capture time.
- **Recovery and reset.** Provider recovery does not clear `last`: the
  reading simply keeps ageing until a new success. Nothing persists across
  MCU reset, so every signal starts empty at boot.
- **Outputs.** `read()` of an output signal reports the last *committed*
  value, with its age measured from when the provider confirmed the write.
  A pending write is shown separately (`pending()`), and an output never
  written has `last == std::nullopt`.

**Untyped access** is for the console, telemetry, logging and SIL injection.
It uses a tagged union over the native kinds:

```cpp
using Value = std::variant<gpio::Level, bool, std::uint32_t, std::int32_t,
                           EnumValue,          // {enum descriptor id, underlying u16}
                           QuantityValue>;     // {unit id, float}

Sample<Value> io.read_any(SignalId id);   // same status/last semantics
Status io.write_any(SignalId id, const Value& value);
// Rejects a kind mismatch (invalid_argument), an `in` signal
// (invalid_argument), and an inout signal not in `out` mode or an inactive
// group member (wrong_mode).
```

`wrong_mode` and `inactive` are signal-layer statuses in `io::Status` and
`io::SampleStatus`. They are not added to the transport-level `hal::Status`.

`std::variant` is used deliberately here. It is allocation-free and
exception-free in this usage: access goes through `std::visit` or
`std::get_if`, never the throwing `std::get`. The alternatives are all
trivially copyable, so the variant never becomes valueless. The descriptor
records each signal's kind, so `read_any` produces the native alternative
and console or telemetry formatting follows from the variant.

- Units are a small zero-cost `Quantity<Dimension, Rep>` type with `float`
  as the representation for `quantity` signals. Unit mismatches are compile
  errors in application code, as they already are in the description. This is
  deliberately minimal (SI base dimensions, a few derived units, no runtime
  cost); it is not `mp-units`, though it could later be swapped for it.
- Integer kinds are never silently widened to float. Arithmetic on raw codes
  is the application's choice, and the `float` view is opt-in.

### Sampling

The signal layer, not each chip driver, owns *when* channels are sampled.

- Each `sample.period` becomes an entry in a generated **sampling plan**,
  grouped by serialization domain. Within a domain, the plan orders requests
  to balance load.
- Channels whose provider samples autonomously (MCU ADC with DMA, SMC
  offload) skip the plan. The provider pushes samples into the signal's cache.
- The plan's budget numbers are the ones the checker verified (rule 11).
  `io stats` reports achieved rate against declared rate per domain, so a slow
  bridge shows up as a measured shortfall rather than silently stale data.

### Conversions and filters

- Conversions and filters are a library of C++ `constexpr`-configurable
  function objects. Their signatures (input unit, output unit, typed
  arguments) are declared in `lib/io/conversions.yaml`, and a host test checks
  each declaration against the C++ implementation.
- Each signal's pipeline is generated as a type: a
  `std::tuple<Divider, NtcBeta>` with constexpr arguments. Conversion is
  therefore statically dispatched and inlinable, with no `switch` on a
  conversion enum.
- Calibration overrides (per-unit gain and offset from OTP or a file) are a
  pipeline stage that reads a store, and are declared in the description.

### Output safety is application policy

The signal layer does not apply "safe" values when a provider is lost, and
it has no `safe:` property (**decided**). Deciding what an output should do
when its device disappears, or at startup before the application is ready,
belongs to application state machines. They can observe the conditions they
need:

- `Sample::status` / `Status::unavailable` on reads and writes;
- the provider's `Readiness` (health and generation) through the output's
  descriptor;
- `io::Runtime` readiness-change events posted to the scheduler.

The device layer does one thing on its own: after a provider recovers, it
re-applies the **last commanded** state of its deferred pins and analog
outputs (see [GPIO](#gpio-two-line-classes)). That restores what the
application last asked for; it does not choose a value of its own. An output
never written since boot stays at the hardware reset state.

### Synthetic signals

Firmware-produced values (ioconfig's synthetic store) are signals with
`from: synthetic`. Application code writes them through an
`io::SyntheticRef<T>`. Everything else treats them like hardware inputs:
telemetry, age reporting and alerts.

## Runtime: byte streams

Phase 6. UART, USB CDC and TCP all carry raw bytes, and before this phase
each had its own console transport with its own input buffering and output
framing (the specification has what was built: [byte streams](../spec/io.md#byte-streams)). A byte stream becomes one more IO interface: providers are
the UARTs, the USB device and TCP listeners; consumers are consoles, serial
device drivers and bridges, which never know which kind of port they have.

### `io::stream::Port`

A copyable `{owner, index, ops}` handle, task context only. Providers buffer
in their interrupts or network callbacks; nothing here waits.

| Operation | Meaning |
| --- | --- |
| `peek() -> span<const uint8_t>` | The oldest unread bytes, contiguous (may be less than all that is buffered). |
| `consume(n)` | Releases `n` peeked bytes (and opens a TCP window). |
| `write(pieces) -> bool` | Copies every piece before returning, or none: a log line or reply is never split. False when it does not fit (counted as a dropped frame). |
| `writable() -> size_t` | Bytes that a write would accept now. |
| `session() -> uint32` | 0 while nothing is connected; a new value on every connection, link reset or line reconfiguration. Buffers are flushed at a change, so a consumer that sees a new session starts afresh (a console resets its line editor). A UART is session 1 from init. |
| `configure(LineSettings)` | Baud, data bits, parity, stop bits; only where the provider declares `configurable`. |
| `counters()` | Bytes in and out, dropped input bytes, dropped output frames, line errors (framing, overrun, parity). |

Input overflow drops bytes and counts them; it never blocks the sender.
There is no flow control at first; RTS/CTS and RS-485 direction control are
capabilities a later UART provider can add.

### Interface and providers

`stream` is **exclusive**: one consumer per port. Its capabilities are
`rx_buffer` and `tx_buffer` (information), `max_write` (largest atomic
write), `sessions` (`fixed` for a UART, `connections` for USB and TCP), and
for UARTs `baud` and `configurable`. Consumers require buffer sizes, a
`max_write` and, for devices, a baud.

| Provider | Binding | Notes |
| --- | --- | --- |
| STM32 U(S)ART | `st/stm32-usart` gains a driver | RX interrupt per byte into a ring; TX DMA from the existing double buffer. USART3 through the board's hooks; other instances need board traits, as for I2C. |
| STM32 USB CDC | `st/stm32-usb` gains a driver | Wraps the existing CDC transport; a session starts when the host opens the port. |
| TCP listener | `daveos/lwip-tcp`, one node per listening port, on the `ip` port of the lwIP node | Wraps `net::TcpServer` (one client; a second is reset). A session per connection. |
| Host | `daveos/host-stdio`; tests: `test/loopback-stream` | The host console and in-process stream pairs. |

### Hardware validation without wiring

The host is the far end: a board bridges a TCP listener to its USB CDC
port, and on the host `socat` (or the test itself) echoes the USB serial
device back. Bytes sent to the board over TCP come back over TCP only if
they crossed both stream providers and the bridge twice. The ST-LINK UART
stays the console, so the existing HIL harness keeps working.

### Consumers

- **Console** (`daveos/console`): consumes any subset of stream ports
  (`port0` to `port3`, each optional). It is one command source and one log
  subscriber: every log line goes to every connected port, and each port has
  its own line editor and echo, so a command typed on the USB port and one
  typed over TCP are both accepted, and either session can come and go. It
  is today's `console::Module` behavior over any ports, so the three
  transport-specific consoles collapse into one.
- **Serial devices**: drivers that consume a port and require a baud, for
  example a line-oriented device (NMEA GPS) or Modbus RTU later.
- **Bridges**: `daveos/stream-bridge` copies bytes both ways between two
  ports (a TCP listener to a UART is ser2net); the remote bus can serve a
  stream port the same way it serves I2C (serial over the LAN).

### Composition and lifecycle

The console stays a hand-composed application module, constructed from
handles the generated aggregate provides, as the SSD1306 display module is
built from a generated device handle (decided with the user). The
description still has a `daveos/console` node: it has no driver, so it gets
no member, but the checker sees it consume its ports (a stream port has one
consumer) and the graph shows it. For it, `io.hpp` adds a data member,
`std::array<io::stream::Port, N> console_ports{usart3.stream(), tcp1000.stream()}`,
listing the present ports, and the composition builds `Console console{platform,
io.console_ports}`. Which ports a build has is decided in one place, the
description (`when:` on the `uart`, `usb` and `tcp` features); the meson
components shrink to that one console member.

Consoles carry the logs that report IO faults, which collided with the
runtime's original all-or-nothing initialization: a failing sensor bus must not take
the console down with it. The proposal is **failure isolation**: a node
whose init fails is reported and left down, together with the nodes that
depend on it (transitively, from `kEdges`); every other node initializes,
and the runtime's own init succeeds. `io tree` shows the failed node and
the nodes left down because of it. The console's stream provider starts in
the runtime's stage 1, which runs before the other modules' stage 1, so it
is up before the first module logs anything that matters, and the logger
already buffers records from before that.

## Generated code

The generator (`tools/daveos_io/gen_cpp.py`) reads the **checked IR** only, never the
YAML. It stays inside F5's boundary. It emits exactly what the existing
`examples/stm32_console/meson.build` composition already emits: includes,
member declarations with brace initializers (for example
`I2cBus i2c1{platform};` and `Display display{i2c1, I2cBus::device<1>(i2c1)};`),
module-list entries, and `constexpr` data. It emits **no constructors, member
functions or other function bodies**. A brace initializer that passes
references and generated constants is selection and wiring, not behavior;
all logic stays in the hand-written driver and runtime types.

| Output | Contents |
| --- | --- |
| `io_config.hpp` | `constexpr` config structs for every node, signal descriptors, the sampling plan, the init-order table, the ID enum and `InputRef`/`OutputRef` constants. |
| `io_composition.hpp` | The aggregate `gen::Io`: one member per present node in provider-first order, each with a brace initializer, plus the `io::Runtime` member. No constructor. The application holds it as one F5 member (`gen::Io io{platform};`). |
| `io.json` | The [elaborated model](#the-elaborated-model-and-tooling). |
| `io_report.txt` | Human-readable summary: tree, effective presence, resource map, per-domain budget. |
| `io.d` | Depfile listing every input YAML, binding and include, for Meson. |

**Provenance header.** Every generated output records the inputs it was
generated from:
- C++ headers and text reports start with a comment block naming the
  generator and listing the repository-relative path of every input. That
  covers each description, include, component and binding, plus
  `lib/io/units.yaml`, `interfaces.yaml`, `conversions.yaml` and `io.lock`.
  This is the same list the depfile gives Meson.
- `io.json` cannot hold comments, so it carries the same list in
  `_meta.inputs`.
- Paths are sorted, and the header has no timestamps or absolute paths, so
  identical inputs produce byte-identical outputs.

### Composition sketch

```cpp
// GENERATED from app.io.yaml. Do not edit.
// An aggregate: no constructor, no member functions. Order is provider-first,
// so each default member initializer only names earlier members. Constructors
// are passive; handle creation (`bind`, `device<>`) takes addresses only.
namespace gen {
  struct Io {
    Platform& platform;                              // supplied by aggregate init
    board::I2c1 i2c1{platform};                      // hand-written board wrapper
    board::Spi1 spi1{platform};
    drivers::Mcp3425 adc0{board::I2c1::device<0>(i2c1), kAdc0};
    drivers::Sc18is604 bridge0{board::Spi1::device<0>(spi1), kBridge0};
    drivers::Nca9555 sam_exp{drivers::Sc18is604::i2c<0>(bridge0), kSamExp};
    drivers::Ads7138 sam_adc_a{drivers::Sc18is604::i2c<1>(bridge0), kSamAdcA};
    io::Runtime<Topology, board::I2c1, board::Spi1, drivers::Mcp3425,
                drivers::Sc18is604, drivers::Nca9555, drivers::Ads7138>
        runtime{"io", i2c1, spi1, adc0, bridge0, sam_exp, sam_adc_a};
  };
}  // namespace gen
```

The application's F5 feature table gets one `io` entry with member
`gen::Io io{platform};` and module `io.runtime`. `gen::Io` is generated at
*build* time by a `custom_target`, so a change to a description rebuilds it
without reconfiguring. That is also why it is one aggregate the existing
`Components` struct holds as a single member, rather than text spliced into
`composition.hpp.in`, which is produced at configure time.

IRQ routing for MCU providers stays in per-feature C++ sources selected by
Meson, as F5 requires. Board wrapper types (`board::I2c1`) stay hand-written,
because they carry board-validated timing values (TIMINGR) that the
description only references. The topology tables `io::Runtime` uses (init
order, edges, policies) are `constexpr` data in `io_config.hpp`; the
traversal logic lives in hand-written `lib/io` code.

### Meson integration

```meson
io = daveos_io.generate(
  'app.io.yaml',
  board: get_option('board'),
  features: get_option('features'),
)
executable('app', sources, io.sources, dependencies: [io.dependency, ...])
```

- `daveos_io` is a small Meson module-like helper in `meson/io.meson`. It runs
  the checker and generator as one `custom_target` with a depfile.
- The resolved feature list already written beside the firmware (F5) is
  extended with the IO model's hash, so a HIL result records exactly which
  topology was built.
- Bindings name their Meson dependencies, so the generator can report "node
  `bridge0` requires dependency `daveos-drivers`". It does not add
  dependencies itself, because selection stays in Meson.

## The elaborated model and tooling

`io.json` is the contract for every tool. It has its own JSON Schema
(`lib/io/schema/model.schema.json`) and a `schema_version`, and contains:

- nodes: path, compatible, resolved properties with units, consumed and
  provided port edges, effective presence predicate, init index,
  serialization domain;
- signals: ID, path, unit, value kind, source or destination channel, the
  full conversion pipeline with constants, sample period, and
  presence;
- source locations for **every** value, with the list of overlays that
  touched it;
- the resource map (pins, addresses, chip selects, DMA, IRQs) and the budget
  report;
- metadata: git hash, board, features, `io.lock` hash.

A small Python package `daveos_io.model` loads it into typed dataclasses.
Downstream generators (protobuf, telemetry, alerts, schematic comparison,
signal graph) consume that package and nothing else. Because each binding
states which property is the "device" and which is the "channel", schematic
location keys can be derived generically.

## Host, fake and SIL builds

- **Same description, different providers.** A host build applies a platform
  overlay (`platform/host/io.yaml`) that maps each MCU-root compatible to a
  fake provider: `st/stm32-i2c` to `fake/i2c-script`, MCU GPIO to
  `fake/gpio`. Chip drivers and bridges above them are the *real* drivers.
  This means bridge state machines are tested on the host against scripted
  upstream behavior, including injected NACK, timeout, and node-lost-config
  cases.
- **Signal injection for SIL** works at the signal layer by ID: inject raw,
  volts or converted values, with explicit source precedence. One documented
  rule replaces ioconfig's two SIL semantics.
- **Remote-bus loopback**: the host build can run `RemoteBusServer` against
  fake providers, and a second process uses `RemoteI2c`. This gives end-to-end
  tests of the remote protocol without hardware.

## Worked example

This is the NUCLEO-H563 console with today's MCP3425 and SSD1306 on I2C1, plus
a SAM2-style sensor board behind an SC18IS604 on SPI1:

```yaml
# examples/stm32_console/app.io.yaml
schema: daveos-io/1
include: [platform/stm32/nucleo/h563/board.io.yaml]   # defines i2c1, spi1, mcu gpio

devices:
  adc0: {compatible: microchip/mcp3425, bus: i2c1 @ 0x68}
  oled: {compatible: solomon/ssd1306,   bus: i2c1 @ 0x3c, when: features has display}

  bridge0:
    compatible: nxp/sc18is604
    bus: {from: spi1, cs: mcu.PD14, mode: 3, rate: 1 MHz}
    reset: mcu.PF3
    irq: mcu.PF4
    i2c_rate: 100 kHz

instances:
  sam:
    component: components/sam2.io.yaml
    bus: bridge0.i2c
    irq: bridge0.gpio.0

signals:
  probe_V:
    from: adc0.ch.0
    unit: V
    sample: {period: 100 ms}
```

What the checker reports (`io_report.txt`, abbreviated). The init order is
provider-first: `adc0` and `oled` depend only on `i2c1`, so they keep their
declaration position ahead of `bridge0`. Every `sam.*` node follows
`bridge0`, which it consumes.

```
init order: mcu, i2c1, spi1, adc0, oled, bridge0, sam.exp, sam.adc_a, sam.rh, sam.baro
domains:
  i2c1           2 devices   load 1.2%   (probe_V 10 Hz)
  bridge0.i2c    4 devices   load 31.0%  (sam.* 52 transactions/s @ ~6 ms)   ok (<50%)
resources: PB8 PB9 -> i2c1; PA5 PB5 PG9 -> spi1; PD14 -> bridge0.cs; PF3 PF4 -> bridge0
presence: oled when features has display
```

Moving the SAM board to MCU I2C2 is a one-line change, `bus: i2c2`. Moving it
behind a second DaveOS board is `bus: remote0.i2c` plus a `remote0` node. The
component file, the drivers and the signal names stay the same, and the
checker recomputes budgets for the new domain.

## Alternatives considered

**Zephyr devicetree (DTS + YAML bindings, `python-devicetree`/edtlib).**
- For: mature, well known, has bindings, labels, overlays and
  `/delete-node/`. Its consumer/provider pattern (controller nodes, phandles,
  specifier cells) is close to what we need.
- Against:
  - It has no first-class signal layer. Signals would have to be
    `zephyr,user` properties or a separate format, which recreates the device
    and signal blur.
  - Phandle-plus-cells encoding is awkward for typed attachments and has no
    units.
  - Its tree shape (child-of-bus) does not express a bridge that consumes
    several upstream ports.
  - Capability matching and budget checks would still be custom work.
- Decision: **borrow its concepts and vocabulary** (`compatible`, bindings,
  labels, overlays, `status`/presence), not its syntax.

**CUE.**
- For: excellent at exactly the schema, constraint and unification checks
  described here, with strong errors.
- Against: a Go toolchain dependency, a learning curve, and graph-level checks
  (acyclicity, budgets, line timing classes) would still be Python.
- Decision: kept as a possible *front end* later. The IR boundary makes that
  cheap.

**Python DSL (descriptions as Python code).**
- For: maximum expressiveness, no parser.
- Against: descriptions become programs. They are harder to check
  exhaustively, harder for non-programmers to review, and harder to keep
  source locations meaningful.
- Decision: rejected for descriptions. Python remains the checker's
  implementation language.

**KDL / TOML / a custom grammar.**
- KDL fits node graphs nicely but is unfamiliar. TOML is poor for nested
  graphs. A custom grammar would mean maintaining a parser and editor support.
- Decision: strict YAML wins on familiarity and tooling (editor schema support
  through the JSON Schema). Its usual footguns are removed by the strict
  loader.

**Template-only C++ composition, with no external language.**
- For: the compiler would do all the checking.
- Against: resource conflicts, presence enumeration, budgets and tool export
  are painful or impossible in `constexpr`, and error messages would be
  template backtraces.
- Decision: the generated C++ keeps `static_assert` backstops (unique
  addresses, interface kinds), but the primary checker is external.

## Phasing

Each phase is independently useful and shippable, with host tests first and
hardware validation stated explicitly per [AGENTS.md](../../AGENTS.md).

1. **Language and checker, no codegen.**
   - Strict loader, binding schema, IR, checks 1 to 7 and 12.
   - Bindings for `st/stm32-i2c`, `st/stm32-spi`, `microchip/mcp3425` and
     `solomon/ssd1306`.
   - A description of the current H563/H755 console that reproduces today's
     hard-coded `I2cBus` address table (`{0x68, 0x3c}`).
   - Golden-error tests.
2. **Composition codegen for existing drivers.**
   - Generate `IoComposition` for the existing I2C wiring.
   - Replace the hand-written device tables in `examples/stm32_console`.
   - `io::Runtime` with readiness, `io tree` and `io scan`, absorbing
     `hal::I2cModule`.
   - Validation: host tests, both ARM builds, and the existing I2C HIL cases
     unchanged.
3. **GPIO interfaces and the first bridge.**
   - `gpio::Line`/`gpio::Pin`, check 8, `drivers::Nca9555`, and
     `drivers::BitBangI2c` (needs no new hardware: two Nucleo pins plus the
     MCP3425).
   - Readiness generations and recovery.
   - HIL: the same MCP3425 HIL suite over the bit-banged bus.
4. **Signal layer.**
   - Units, conversions, pipelines, `Sample<T>`, the sampling plan and check
     11, `io.lock`, and `io.json` with the Python model package.
5. **Remote bus.**
   - The DaveOS remote-bus protocol, server and `RemoteI2c`, with the
     security placeholders only.
   - Host loopback tests, then HIL on the local H563 + H755 Ethernet fixture,
     which needs a two-board configuration in the HIL harness.
   - Then `RemoteGpio`, and `RemoteSpi` if a SPI device is available on the
     serving board.

**Not scheduled:** SC18IS604, AD330x E2B and SMC offload. They stay in this
document only as design-validation cases for the bridge abstractions.

## Decisions

Recorded from review on 2026-11-26.

| # | Question | Decision |
| --- | --- | --- |
| D1 | MCU resource modelling | **Pins and peripheral instances are claimed only, for conflict checking.** No pin-mux, AF or clock generation; that stays in board code. |
| D2 | Signal representation | **Each signal has an exact native kind** (`level`, `bool`, `uint`, `int`, `enum`, `quantity`). Float is a *view*, present only for `quantity` signals and for integer signals with an explicit `scale:`. Untyped access uses a `std::variant` tagged union. |
| D3 | Remote protocol security | **Out of scope.** Only placeholders: reserved frame flag and trailer, and a `net::Datagram` consumed port that a future secure transport node could provide. |
| D4 | g2 compatibility | **None.** No porting of g2 targets and no ioconfig converter. The FERN lab setup is not used. Bridging is validated on the local H563 + H755 Ethernet fixture. |
| D5 | Output safety | **Application state machines.** The signal layer has no `safe:` values. The device layer only re-applies the last commanded state after recovery. |
| D6 | Binding location | **Next to each driver.** Each binding is a YAML block comment inside the header it describes (`lib/drivers/mcp3425.h` embeds `microchip/mcp3425`); MCU pin tables sit in each chip's `platform.h`. Only cross-cutting definitions (interface kinds, units, conversion signatures, schemas) live in `lib/io/`. The checker finds bindings through the selected Meson dependencies' directories, not a global search path; duplicate compatibles are an error. `io-check --list-bindings` prints the full set. |
| D7 | Freshness | **Expose age, not staleness.** No `stale_after:` or `stale` status. `Sample` carries the last attempt's status and an `std::optional` last good reading with its age. A never-read signal has no reading and no age, fixing ioconfig's time-since-boot age. See [C++ API](#c-api). |
| D8 | Signal direction | **One namespace, fixed direction.** Inputs and outputs share one declaration map, ID space and descriptor table. Direction (`in`, `out`, `inout`) is fixed and encoded in the handle type, so writing an input is a compile error. Only `inout` signals have a mutable mode, as a deferred, task-context request that cannot change the native kind. Configurable channels use exclusive groups of fixed-direction signals. Outputs may expose a `readback` view. See [Direction and mode](#direction-and-mode). |

## Open questions

None remaining. The fixture details from the former open question are now
recorded below.

## Two-board fixture

Recorded on 2026-11-26 from the running boards, using read-only console
commands (`net status`, `help`) over each ST-LINK UART at 1 Mbaud, 8N1.

| Board | ST-LINK serial | USB CDC console (serial) | IP (DHCP) | MAC | I2C device | Identified by |
| --- | --- | --- | --- | --- | --- | --- |
| NUCLEO-H563ZI | `0043001A3433510E37363934` | `DaveOS H563 console` (`0064004D3332511138363236`) | 192.168.1.207 | 02:00:3d:14:5b:ab | MCP3425 @ 0x68, I2C1 | `adc` command module present |
| NUCLEO-H755ZI-Q | `002E002D3234510233353533` | `DaveOS H755 console` (`001C00373233510C33373736`) | 192.168.1.147 | 02:00:44:06:41:41 | SSD1306 @ 0x3c, I2C1; NCA9555 @ 0x20, I2C4 | `display` command module present; user confirmed H755 |

- **Network.** Both boards and the host (`enp1s0`, 192.168.1.16) are on one
  switched /24 LAN with gateway 192.168.1.1, at 100M full duplex. There is no
  point-to-point cable. Addresses are DHCP-assigned and may change; the
  stable identities are the ST-LINK serials and the MACs.
- **Firmware at recording.** Both boards ran `cca30ac` (dirty), with about
  33 days of uptime.
- **NCA9555 expander (H755, added 2026-11-26).**
  - Connected to I2C4 on PF14 (SCL) / PF15 (SDA), AF4.
  - A2..A0 are strapped low, so the address is 0x20, confirmed by `io scan
    i2c4`.
  - P1.0 and P1.3 are joined through 500 ohm, for loopback tests. This was
    measured on the board: driving P1.0 low pulls P1.3 low and nothing else,
    though P1.2 was first reported. `exp loopback 8 11` passes. INT is not
    wired.
  - PF14/PF15 are on CN10 at D4/D2 (confirmed by the user).
  - Build feature: `nca9555`.
- **MCU line pair (H755, added 2026-11-26).**
  - PA8 and PE11 are joined through a resistor.
  - Verified before use with OpenOCD register pokes on the halted M7: each
    pin, driven low, high and low, was read back on the other.
  - Build feature: `gpio-loopback`; command: `wire loopback`.
  - The header positions were in doubt: D6 is PA8, per the user.
- **Host access.** The ST-LINK UARTs
  (`/dev/serial/by-id/usb-STMicroelectronics_STLINK-V3_<serial>-if02`, 1 Mbaud)
  are world-accessible. The DaveOS USB CDC consoles
  (`/dev/serial/by-id/usb-DaveOS_DaveOS_<board>_console_<serial>-if00`) are
  `root:dialout 0660`, so they need `dialout` membership in the current login
  session. Both console paths were checked against `net status` and agree
  on the board-to-address mapping.
