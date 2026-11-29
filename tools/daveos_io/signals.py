"""Signals: typing, presence (check 9), pipelines (check 10), sampling (check 11).

A signal names one channel of a provider and gives it a direction, a native
kind and, for quantities, a unit and pipeline (docs/spec/io.md, "Signals"):

    signals:
      button:  {from: mcu.PC13, sample: {period: 20 ms}}         # in, level
      led1:    {to: mcu.PB0, active: high, readback: true,        # out, bool
                sample: {period: 100 ms}}
      probe_V: {from: adc0.ch.0, unit: V, sample: {period: 200 ms}}  # quantity
      sense:   {at: mcu.PE11, modes: [in, out], initial: in}     # inout, level

`attach` runs with the device checks (before optional nodes are pruned, so a
signal keeps its provider); `check` runs after the graph is ordered.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
import itertools

from . import predicate as pred
from .bindings import Consumed
from .conversions import Stage, library
from .diagnostics import Diagnostic, IoError, Location, Note, error
from .expr import evaluate
from .resolve import Removed, SignalNode
from .types import boolean, known_keys, mapping, scalar, sequence, show
from .units import Quantity, Unit, format_quantity, table
from .yaml_strict import Mapping, Node, Sequence

KEYS = ("from", "to", "at", "direction", "kind", "active", "unit", "convert", "filter",
        "sample", "range", "readback", "modes", "initial", "settle", "shared", "mode", "scale",
        "renamed_from", "description")
KINDS = ("level", "bool", "uint", "int", "quantity", "enum")
GPIO = ("gpio", "gpio-in", "gpio-out")
LINE_MODES = {"in": ("input", "pull_up", "pull_down"), "out": ("output", "open_drain")}
MAX_VARIANTS = 4096
WARN_LOAD, FAIL_LOAD = Fraction(1, 2), Fraction(4, 5)


@dataclass
class Signal:
    path: str
    node: SignalNode
    direction: str                       # in | out | inout
    channel: object                      # model.PortRef
    interface: str                       # interface of the provider port
    kind: str
    index: int = -1
    active_low: bool = False             # bool kind only
    unit: Unit | None = None             # display unit (quantity kind)
    unit_name: str | None = None
    stages: list[Stage] = field(default_factory=list)
    filter: Stage | None = None
    input_dimension: tuple | None = None
    range: tuple[Fraction, Fraction] | None = None
    period: Fraction | None = None       # seconds
    readback: bool = False
    modes: list[str] = field(default_factory=list)
    initial: str | None = None           # inout: the start mode
    start: bool | None = None            # out: start level (asserted / high)
    settle: Fraction | None = None       # out: seconds to wait after starting
    shared: bool = False
    line_mode: str | None = None
    volts_per_code: Fraction | None = None
    max_code: int | None = None          # analog outputs
    bits: int | None = None
    signed: bool = False
    domain: str | None = None            # serialization domain (a bus provider)
    cost: Fraction = Fraction(0)         # bus seconds per sample
    location: Location | None = None

    @property
    def invertible(self) -> bool:
        return all(stage.signature.inverse for stage in self.stages)

    @property
    def views(self) -> list[str]:
        result = []
        if self.interface == "analog-in":
            result.append("raw")
            if self.volts_per_code is not None:
                result.append("volts")
        if self.kind == "quantity" and self.interface == "analog-in":
            result.append("float")
        if self.kind == "bool":
            result.append("level")
        if self.readback:
            result.append("readback")
        return result


# ----- attach: typing and check 10 --------------------------------------------
def attach(model, stage) -> None:
    from .model import _resolve_reference  # model imports this module
    model.signals = {}
    for path, node in model.description.signals.items():
        signal = stage.run(_signal, model, path, node, _resolve_reference)
        if signal is not None:
            model.signals[path] = signal
    for index, signal in enumerate(model.signals.values()):
        signal.index = index


def _entry(node: SignalNode, key: str) -> Node | None:
    entry = node.entries.get(key)
    return entry.value if entry is not None else None


def _signal(model, path: str, node: SignalNode, resolve_reference) -> Signal | None:
    for name, entry in node.entries.items():
        if name not in KEYS:
            raise error(entry.defined, f"unknown key '{name}' in signal '{path}' (expected "
                        f"one of: {', '.join(sorted(KEYS + ('when', 'optional')))})")
    sources = [key for key in ("from", "to", "at") if key in node.entries]
    if len(sources) != 1:
        raise error(node.location, f"signal '{path}' needs exactly one of from: (in), to: "
                    "(out) or at: (inout)")
    direction = {"from": "in", "to": "out", "at": "inout"}[sources[0]]
    if "direction" in node.entries:
        declared = scalar(_entry(node, "direction")).value
        if declared != direction:
            raise error(_entry(node, "direction").location, f"direction: {declared} disagrees "
                        f"with {sources[0]}: ({direction})")
    reference = scalar(_entry(node, sources[0]), "channel reference")
    segments = reference.value.split(".")
    absent = [".".join(segments[:n]) for n in range(len(segments), 0, -1)
              if ".".join(segments[:n]) in model.description.removed]
    if absent and absent[0] not in model.devices:
        head = absent[0]
        removed = model.description.removed[head]
        if node.optional:
            model.description.removed_signals[path] = Removed(
                path, f"optional, and its channel's node '{head}' is absent", reference.location)
            return None
        raise error(reference.location, f"signal '{path}' uses '{head}', which is not present "
                    "in this build (check 9); make the signal optional: true or give it the "
                    "same when:", Note(removed.location, removed.reason))
    # Resolve as a consumer of any line or channel; the port decides the interface.
    probe = Consumed(f"{path}.{sources[0]}", "gpio" if direction != "in" else "gpio-in",
                     reference.location)
    channel = _channel(model, node.scope, reference, probe, resolve_reference)
    provider = model.devices[channel.node]
    port = provider.binding.provides[channel.port]
    interface = model.interfaces[port.interface]
    family = "gpio" if port.interface in GPIO or "gpio" in interface.satisfies else port.interface
    if family not in ("gpio", "analog-in", "analog-out"):
        raise error(reference.location, f"'{channel}' is {port.interface}; signals use gpio "
                    "lines and analog channels")
    if channel.index is None and channel.line is None and (port.count or port.names):
        raise error(reference.location, f"choose one channel of '{channel.node}."
                    f"{channel.port}' (for example {channel.node}.{channel.port}.0)")
    signal = Signal(path, node, direction, channel, family, "", location=node.location)
    capabilities = provider.capabilities.get(channel.port, {})
    if family == "gpio":
        _gpio(signal, node, capabilities)
    elif family == "analog-out":
        _analog_out(signal, node, capabilities)
    else:
        _analog(signal, node, capabilities)
    if "shared" in node.entries:
        signal.shared = boolean(_entry(node, "shared"))
        if direction != "in":
            raise error(_entry(node, "shared").location, "only inputs can share a channel")
    sample = _entry(node, "sample")
    if sample is not None:
        body = mapping(sample, "sample")
        known_keys(body, ("period",), "sample")
        if "period" not in body:
            raise error(body.location, "sample needs 'period'")
        period = _quantity(body.get("period"), "time")
        if period.value <= 0:
            raise error(body.get("period").location, "the sample period must be positive")
        signal.period = period.value
    if direction != "out" and signal.period is None:
        raise error(node.location, f"{'input' if direction == 'in' else 'inout'} signal "
                    f"'{path}' needs sample: {{period: <time>}}")
    if signal.readback and signal.period is None:
        raise error(node.location, f"signal '{path}' reads back, so it needs sample: "
                    "{period: <time>}")
    if direction == "out" and signal.period is not None and not signal.readback:
        raise error(sample.location, "an output is sampled only for readback: add "
                    "readback: true or remove sample")
    if "scale" in node.entries:
        raise error(node.entries["scale"].defined, "the float view of raw codes (scale:) is not "
                    "implemented yet; give the signal a unit: instead")
    return signal


def _channel(model, scope, reference, probe, resolve_reference):
    """Resolve as a line first, then as an analog input or output channel."""
    problems = []
    for interface in (probe.interface, "analog-in", "analog-out"):
        probe.interface = interface
        try:
            return resolve_reference(model, scope, reference, probe, "")
        except IoError as problem:
            problems.append(problem)
    # Report the attempt that matched the port's interface (an index out of
    # range, say) rather than an interface mismatch, when there is one.
    for problem in problems:
        if not any(" needs " in d.message for d in problem.diagnostics):
            raise problem
    raise problems[0]


def _quantity(node: Node, kind: str) -> Quantity:
    quantity = evaluate(scalar(node, "expression").value, node.location, None)
    expected = table().quantity(kind)
    quantity = table().as_difference(quantity) if quantity.affine is not None and \
        kind != "temperature" else quantity
    if quantity.dimension != expected:
        raise error(node.location, f"expected {kind}, got {table().describe(quantity.dimension)}")
    return quantity


def _gpio(signal: Signal, node: SignalNode, capabilities: dict) -> None:
    active = _entry(node, "active")
    kind = scalar(_entry(node, "kind")).value if "kind" in node.entries else None
    if active is not None:
        value = scalar(active).value
        if value not in ("low", "high"):
            raise error(active.location, "active is low or high")
        signal.active_low = value == "low"
    inferred = "bool" if active is not None else "level"
    if kind is not None and kind != inferred:
        where = _entry(node, "kind").location
        if kind == "bool":
            raise error(where, "a bool GPIO signal needs active: low or high (its polarity)")
        if kind == "level":
            raise error(where, "a level signal has no polarity; remove active:")
        raise error(where, f"a GPIO line gives kind level or bool, not {kind}")
    signal.kind = inferred
    for key in ("unit", "convert", "filter", "range"):
        if key in node.entries:
            raise error(node.entries[key].defined, f"'{key}' applies to quantity signals")
    if "readback" in node.entries:
        signal.readback = boolean(_entry(node, "readback"))
        if signal.readback and signal.direction == "in":
            raise error(node.entries["readback"].defined, "readback applies to outputs")
        if signal.readback and capabilities.get("readback") is not True:
            raise error(node.entries["readback"].defined, f"'{signal.channel.node}."
                        f"{signal.channel.port}' does not declare the readback capability")
    if signal.direction == "inout":
        if capabilities.get("switchable") is not True:
            raise error(node.location, f"inout signal '{signal.path}' needs a switchable line; "
                        f"'{signal.channel.node}.{signal.channel.port}' does not declare "
                        "switchable: true")
        modes = _entry(node, "modes")
        if modes is None:
            raise error(node.location, "an inout signal lists modes: [in, out]")
        signal.modes = [scalar(item).value for item in sequence(modes).items]
        if sorted(signal.modes) != ["in", "out"]:
            raise error(modes.location, "modes is [in, out]")
        initial = _entry(node, "initial")
        if initial is None:
            raise error(node.location, "an inout signal names its initial: mode")
        signal.initial = scalar(initial).value
        if signal.initial not in signal.modes:
            raise error(initial.location, f"initial: {signal.initial} is not one of its modes")
        if signal.initial == "out":
            raise error(initial.location, "initial: out would need a drive level; start in "
                        "and set_mode(out, value)")
    else:
        if "modes" in node.entries:
            raise error(node.entries["modes"].defined, "'modes' applies to inout signals")
        initial = _entry(node, "initial")
        if initial is not None:
            if signal.direction != "out":
                raise error(initial.location, "'initial' applies to outputs (a start level) "
                            "and inout signals (a start mode)")
            words = {"on": True, "off": False} if signal.kind == "bool" else \
                {"high": True, "low": False}
            value = scalar(initial).value
            if value not in words:
                raise error(initial.location, f"initial for this {signal.kind} output is "
                            f"{' or '.join(words)}")
            signal.start = words[value]
        settle = _entry(node, "settle")
        if settle is not None:
            if signal.start is None:
                raise error(settle.location, "'settle' applies to an output with a start "
                            "level (initial:)")
            quantity = _quantity(settle, "time")
            if quantity.value < 0 or quantity.value > Fraction(1, 10):
                raise error(settle.location, "settle is between 0 and 100 ms (devices wait "
                            "for it at startup)")
            signal.settle = quantity.value
    mode = _entry(node, "mode")
    if mode is not None:
        value = scalar(mode).value
        allowed = LINE_MODES["in" if signal.direction == "in" else "out"]
        if signal.direction == "inout":
            allowed = LINE_MODES["in"] + LINE_MODES["out"]
        if value not in allowed:
            raise error(mode.location, f"mode for this signal is one of: {', '.join(allowed)}")
        if value == "open_drain" and capabilities.get("open_drain") is not True:
            raise error(mode.location, f"'{signal.channel.node}.{signal.channel.port}' does not "
                        "declare open_drain")
        if value in ("pull_up", "pull_down") and capabilities.get("line") != "immediate":
            raise error(mode.location, "pull modes need an immediate (MCU) line")
        signal.line_mode = value


def _analog(signal: Signal, node: SignalNode, capabilities: dict) -> None:
    if signal.direction != "in":
        raise error(node.location, f"'{signal.channel.node}.{signal.channel.port}' is an analog "
                    "input; quantity outputs need an analog-out provider (not implemented)")
    for key in ("active", "modes", "initial", "readback", "mode"):
        if key in node.entries:
            raise error(node.entries[key].defined, f"'{key}' does not apply to analog inputs")
    signal.bits = capabilities.get("bits")
    signal.signed = capabilities.get("signed") is True
    full_scale = capabilities.get("full_scale")
    if full_scale is not None and signal.bits:
        steps = 2 ** (signal.bits - 1 if signal.signed else signal.bits)
        signal.volts_per_code = full_scale.value / steps
    raw_kind = "int" if signal.signed else "uint"
    quantity = "unit" in node.entries or "convert" in node.entries
    kind = scalar(_entry(node, "kind")).value if "kind" in node.entries else None
    inferred = "quantity" if quantity else raw_kind
    if kind is not None and kind != inferred:
        raise error(_entry(node, "kind").location, f"this channel gives {inferred} "
                    + ("(it has a unit or conversion)" if quantity else
                       f"({'signed' if signal.signed else 'unsigned'} codes; give a unit: "
                       "for a quantity)"))
    signal.kind = inferred
    if not quantity:
        for key in ("filter", "range"):
            if key in node.entries:
                raise error(node.entries[key].defined, f"'{key}' applies to quantity signals")
        return
    unit_node = _entry(node, "unit")
    if unit_node is None:
        raise error(node.location, f"quantity signal '{signal.path}' needs unit:")
    unit = table().unit(scalar(unit_node).value)
    if unit is None:
        raise error(unit_node.location, f"unknown unit '{scalar(unit_node).value}'")
    signal.unit, signal.unit_name = unit, scalar(unit_node).value
    dimension = table().quantity("voltage") if signal.volts_per_code is not None else \
        table().quantity("dimensionless")
    signal.input_dimension = dimension
    convert = _entry(node, "convert")
    for item in sequence(convert, "list of conversions").items if convert is not None else []:
        stage = library().stage(item, dimension)
        signal.stages.append(stage)
        dimension = stage.output
    if dimension != unit.dimension:
        where = unit_node.location
        raise error(where, f"the pipeline gives {table().describe(dimension)}, but the unit "
                    f"'{signal.unit_name}' is {table().describe(unit.dimension)}",
                    *([Note(signal.stages[-1].location, "last conversion here")]
                      if signal.stages else
                      [Note(where, "the channel gives " + ("volts" if signal.volts_per_code
                                                           else "raw codes"))]))
    filter_node = _entry(node, "filter")
    if filter_node is not None:
        signal.filter = library().stage(filter_node, dimension, "filter")
    range_node = _entry(node, "range")
    if range_node is not None:
        items = sequence(range_node, "range [low, high]").items
        if len(items) != 2:
            raise error(range_node.location, "range is [low, high]")
        bounds = []
        for item in items:
            value = evaluate(scalar(item).value, item.location, None)
            if value.dimension != unit.dimension:
                raise error(item.location, f"range must be {table().describe(unit.dimension)}")
            bounds.append(value.value)
        if bounds[0] >= bounds[1]:
            raise error(range_node.location, "range low must be below high")
        signal.range = (bounds[0], bounds[1])


def _analog_out(signal: Signal, node: SignalNode, capabilities: dict) -> None:
    """A DAC channel: raw codes (uint), or a quantity typed to volts.

    For outputs the pipeline runs from the signal's unit to the channel's
    volts, the reverse of an input; readback goes back through the inverse.
    """
    if signal.direction != "out":
        raise error(node.location, f"'{signal.channel.node}.{signal.channel.port}' is an analog "
                    "output; use to:")
    for key in ("active", "modes", "initial", "mode", "filter", "shared"):
        if key in node.entries:
            raise error(node.entries[key].defined, f"'{key}' does not apply to analog outputs")
    signal.bits = capabilities.get("bits")
    full_scale = capabilities.get("full_scale")
    if signal.bits:
        signal.max_code = 2 ** signal.bits - 1
        if full_scale is not None:
            signal.volts_per_code = full_scale.value / 2 ** signal.bits
    if "readback" in node.entries:
        signal.readback = boolean(_entry(node, "readback"))
        if signal.readback and capabilities.get("readback") is not True:
            raise error(node.entries["readback"].defined, f"'{signal.channel.node}."
                        f"{signal.channel.port}' does not declare the readback capability")
    quantity = "unit" in node.entries or "convert" in node.entries
    kind = scalar(_entry(node, "kind")).value if "kind" in node.entries else None
    inferred = "quantity" if quantity else "uint"
    if kind is not None and kind != inferred:
        raise error(_entry(node, "kind").location, f"this channel takes {inferred} "
                    + ("(it has a unit or conversion)" if quantity else
                       "(raw codes; give a unit: for a quantity)"))
    signal.kind = inferred
    if not quantity:
        if "range" in node.entries:
            raise error(node.entries["range"].defined, "'range' applies to quantity signals")
        return
    unit_node = _entry(node, "unit")
    if unit_node is None:
        raise error(node.location, f"quantity signal '{signal.path}' needs unit:")
    unit = table().unit(scalar(unit_node).value)
    if unit is None:
        raise error(unit_node.location, f"unknown unit '{scalar(unit_node).value}'")
    if signal.volts_per_code is None:
        raise error(node.location, f"'{signal.channel.node}.{signal.channel.port}' declares no "
                    "bits and full_scale, so it takes only raw codes")
    signal.unit, signal.unit_name = unit, scalar(unit_node).value
    dimension = unit.dimension
    signal.input_dimension = dimension
    convert = _entry(node, "convert")
    for item in sequence(convert, "list of conversions").items if convert is not None else []:
        stage = library().stage(item, dimension)
        signal.stages.append(stage)
        dimension = stage.output
    if dimension != table().quantity("voltage"):
        raise error(unit_node.location, f"an analog output's pipeline must end in voltage; "
                    f"from '{signal.unit_name}' it gives {table().describe(dimension)}",
                    *([Note(signal.stages[-1].location, "last conversion here")]
                      if signal.stages else []))
    if signal.readback and not signal.invertible:
        stage = next(s for s in signal.stages if not s.signature.inverse)
        raise error(stage.location, f"readback of '{signal.path}' needs every conversion to "
                    f"invert; '{stage.signature.name}' does not")
    range_node = _entry(node, "range")
    if range_node is not None:
        items = sequence(range_node, "range [low, high]").items
        if len(items) != 2:
            raise error(range_node.location, "range is [low, high]")
        bounds = []
        for item in items:
            value = evaluate(scalar(item).value, item.location, None)
            if value.dimension != unit.dimension:
                raise error(item.location, f"range must be {table().describe(unit.dimension)}")
            bounds.append(value.value)
        if bounds[0] >= bounds[1]:
            raise error(range_node.location, "range low must be below high")
        signal.range = (bounds[0], bounds[1])


# ----- check: presence (9), sampling (11) --------------------------------------
def check(model, stage) -> None:
    for signal in model.signals.values():
        stage.run(_presence, model, signal)
    stage.finish()
    _budget(model, stage)


def _presence(model, signal: Signal) -> None:
    """Under every runtime variant where the signal exists, so does its provider."""
    provider = model.devices[signal.channel.node]
    predicates = [p for p in (signal.node.when, provider.node.when) if p is not True]
    if not predicates:
        return
    names = sorted(set().union(*(pred.variables_in(p) for p in predicates)))
    variables = model.description.variables
    count = 1
    for name in names:
        count *= len(variables[name].values or ())
    if count > MAX_VARIANTS:
        raise error(signal.location, f"{count} runtime variant combinations ({', '.join(names)}) "
                    f"exceed the limit of {MAX_VARIANTS}; check 9 does not sample")
    for values in itertools.product(*(variables[name].values for name in names)):
        assignment = dict(model.description.assignment, **dict(zip(names, values)))
        if _holds(signal.node.when, assignment, variables) and \
                not _holds(provider.node.when, assignment, variables):
            shown = ", ".join(f"{n}={v}" for n, v in zip(names, values))
            raise error(signal.location, f"signal '{signal.path}' is present but its provider "
                        f"'{provider.path}' is not when {shown}",
                        Note(provider.node.location, f"'{provider.path}' is here"))


def _holds(predicate, assignment, variables) -> bool:
    if predicate is True:
        return True
    return pred.partial(predicate, assignment, variables) is True


def _domain(model, signal: Signal):
    """(domain node, bus capabilities) for a channel sampled over a bus, else None."""
    provider = model.devices[signal.channel.node]
    for connection in provider.connections.values():
        if connection.provider is None or connection.interface not in ("i2c", "spi"):
            continue
        bus = model.devices[connection.provider.node]
        return connection.provider.node, bus.capabilities.get(connection.provider.port, {})
    return None


def _budget(model, stage) -> None:
    model.domains = {}
    for signal in model.signals.values():
        if signal.interface != "analog-in" or signal.period is None:
            continue  # GPIO lines are register reads or provider-sampled caches
        provider = model.devices[signal.channel.node]
        capabilities = provider.capabilities.get(signal.channel.port, {})
        conversion = capabilities.get("conversion_time")
        if conversion is not None and signal.period < conversion.value:
            stage.add(error(signal.location, f"'{signal.path}' samples every "
                            f"{_seconds(signal.period)}, faster than '{signal.channel.node}."
                            f"{signal.channel.port}' converts ({_seconds(conversion.value)})"))
            continue
        found = _domain(model, signal)
        if found is None:
            continue
        domain, bus = found
        rate = bus.get("rate") or bus.get("max_rate")
        transactions = capabilities.get("sample_transactions")
        size = capabilities.get("sample_bytes")
        if rate is None or transactions is None or size is None:
            continue
        bit = 1 / rate.value
        latency = bus.get("latency_per_transaction")
        overhead = (latency.value if latency is not None else 0) + 9 * bit  # address byte
        signal.domain = domain
        signal.cost = transactions * overhead + size.value * 9 * bit  # 9 bit times a byte
        model.domains.setdefault(domain, []).append(signal)
    for domain, signals in model.domains.items():
        load = sum((s.cost / s.period for s in signals), Fraction(0))
        percent = f"{float(load) * 100:.1f}%"
        if load > FAIL_LOAD:
            stage.add(error(signals[0].location, f"sampling on '{domain}' needs {percent} of "
                            "its time, above the 80% limit (check 11)",
                            *[Note(s.location, f"'{s.path}' every {_seconds(s.period)}")
                              for s in signals]))
        elif load > WARN_LOAD:
            model.warnings.append(Diagnostic(signals[0].location, f"sampling on '{domain}' "
                                             f"needs {percent} of its time (above 50%)",
                                             severity="warning"))
    stage.finish()


def _seconds(value: Fraction) -> str:
    return format_quantity(Quantity(value, table().quantity("time")))


def budget_lines(model) -> list[str]:
    lines = []
    for domain, signals in model.domains.items():
        load = sum((s.cost / s.period for s in signals), Fraction(0))
        lines.append(f"  {domain}: {float(load) * 100:.1f}% of bus time")
        for s in signals:
            lines.append(f"    {s.path}: {_seconds(s.cost)} per sample every "
                         f"{_seconds(s.period)} ({float(s.cost / s.period) * 100:.1f}%)")
    return lines


def describe(signal: Signal) -> str:
    """One report line."""
    parts = [signal.direction, signal.kind]
    if signal.kind == "bool":
        parts.append(f"active {'low' if signal.active_low else 'high'}")
    if signal.unit_name:
        parts.append(signal.unit_name)
    if signal.stages:
        parts.append("convert " + " -> ".join(s.signature.name for s in signal.stages))
    if signal.filter:
        parts.append(f"filter {signal.filter.signature.name}")
    if signal.period is not None:
        parts.append(f"every {_seconds(signal.period)}")
    if signal.modes:
        parts.append(f"modes {'/'.join(signal.modes)} initial {signal.initial}")
    if signal.start is not None:
        words = ("on", "off") if signal.kind == "bool" else ("high", "low")
        parts.append(f"starts {words[0] if signal.start else words[1]}")
    if signal.settle:
        parts.append(f"settles {_seconds(signal.settle)}")
    if signal.channel.line is not None:
        parts.append("early")
    if signal.line_mode:
        parts.append(f"mode {signal.line_mode}")
    views = signal.views
    if views:
        parts.append("views " + ",".join(views))
    return ", ".join(parts)
