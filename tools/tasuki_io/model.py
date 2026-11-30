"""Checks 2-7: schema, typing, graph, capabilities and resources.

Input is the resolved Description (resolve.py) plus bindings and interfaces;
output is the checked Model, the only thing generators read. Each stage
collects diagnostics across all nodes and stops the pipeline if any fail:

    2 schema        every entry is a declared property or consumed port;
                    required ones are present; values are typed
    4 typing        every connection resolves (through component parameters)
                    to a provided port of a compatible interface; attachment
                    fields are complete and typed; line references resolve
    5 graph         edges point consumer -> provider; the graph is acyclic;
                    every node reaches a platform root (a binding with
                    `resources`); init order is provider-first, ties in
                    declaration order
    6 capabilities  each consumer requirement holds against the provider's
                    declared capability (an undeclared capability fails)
    7 resources     attachment keys and I2C address spans are unique per
                    port, exclusive lines have one consumer, shared reads
                    are all `shared`, MCU pins and instances are claimed once
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
import re

from . import signals
from .bindings import Binding, Consumed, Interface, Provided
from .diagnostics import Diagnostic, IoError, Location, Note, error
from .expr import evaluate
from .resolve import Description, DeviceNode, Scope
from .types import PropertySpec, check, mapping, scalar, show
from .units import Quantity, table
from .yaml_strict import Mapping, Node, Scalar

# label(.label)*(.port)?(.index | .LINE)?  e.g. i2c1, bridge.gpio.2, mcu.PD14, $bus
_REF = re.compile(r"(\$?[a-z][a-z0-9_]*)((?:\.[A-Za-z][A-Za-z0-9_]*)*)(?:\.(\d+))?$")


# ----- model -----------------------------------------------------------------
@dataclass
class PortRef:
    """A resolved reference to a provided port, optionally one line of it."""
    node: str
    port: str
    index: int | None = None     # numbered line
    line: str | None = None      # named line (e.g. PB8)

    def __str__(self) -> str:
        text = f"{self.node}.{self.port}"
        if self.index is not None:
            text += f".{self.index}"
        if self.line is not None:
            text += f".{self.line}"
        return text

    def line_key(self) -> tuple | None:
        if self.index is None and self.line is None:
            return None
        return (self.node, self.port, self.index if self.line is None else self.line)


@dataclass
class Connection:
    consumer: str
    port: str                    # consumed port name
    interface: str               # consumer's interface
    provider: PortRef | None     # None: optional port left unconnected
    attachment: dict[str, object]
    location: Location
    note: str = ""               # why it is unconnected, when it is


@dataclass
class Claim:
    """An exclusive resource: an MCU pin or instance, or a line used by an attachment."""
    kind: str                    # pin | instance | line
    owner: str                   # node path
    what: str                    # property or attachment field name
    key: tuple
    location: Location


@dataclass
class Device:
    path: str
    node: DeviceNode
    binding: Binding
    properties: dict[str, object]
    connections: dict[str, Connection] = field(default_factory=dict)
    claims: list[Claim] = field(default_factory=list)
    capabilities: dict[str, dict[str, object]] = field(default_factory=dict)  # port -> cap
    init_index: int = -1

    @property
    def compatible(self) -> str:
        return self.binding.compatible


@dataclass
class Model:
    description: Description
    bindings: dict[str, Binding]
    interfaces: dict[str, Interface]
    devices: dict[str, Device]                     # declaration order
    order: list[str]                               # init order, provider-first
    roots: list[str]
    signals: dict = field(default_factory=dict)     # path -> signals.Signal
    domains: dict = field(default_factory=dict)     # bus path -> sampled signals
    warnings: list[Diagnostic] = field(default_factory=list)

    def edges(self) -> list[tuple[str, str, str]]:
        """(consumer, provider, label) for every dependency, including pins."""
        result = []
        for device in self.devices.values():
            for connection in device.connections.values():
                if connection.provider is not None:
                    result.append((device.path, connection.provider.node,
                                   _connection_label(connection)))
            pins: dict[str, list[str]] = {}
            for claim in device.claims:
                pins.setdefault(claim.key[1], []).append(f"{claim.what}={claim.key[-1]}")
            for target, items in pins.items():
                if target != device.path:
                    result.append((device.path, target, ", ".join(items)))
        return result


def _connection_label(connection: Connection) -> str:
    label = connection.port
    extras = []
    for name, value in connection.attachment.items():
        if isinstance(value, int) and not isinstance(value, bool) and name == "address":
            extras.append(f"0x{value:02x}")
        else:
            extras.append(f"{name}={show(value)}")
    target = connection.provider
    via = target.port if target.index is None and target.line is None else str(target)[len(target.node) + 1:]
    text = f"{label} → {via}"
    return text + (f" @ {', '.join(extras)}" if extras else "")


# ----- driver ----------------------------------------------------------------
class _Stage:
    """Collect diagnostics across nodes; raise once at the end of a stage."""

    def __init__(self):
        self.diagnostics: list[Diagnostic] = []

    def run(self, function, *args):
        try:
            return function(*args)
        except IoError as problem:
            self.diagnostics += problem.diagnostics
            return None

    def add(self, problem: IoError) -> None:
        self.diagnostics += problem.diagnostics

    def finish(self) -> None:
        if self.diagnostics:
            raise IoError(self.diagnostics)


def build(description: Description, bindings: dict[str, Binding],
          interfaces: dict[str, Interface]) -> Model:
    model = Model(description, bindings, interfaces, {}, [], [])
    stage = _Stage()
    for path, node in description.nodes.items():
        device = stage.run(_schema, node, bindings, path)
        if device is not None:
            model.devices[path] = device
    stage.finish()
    for device in model.devices.values():
        stage.run(_capabilities_of, device, interfaces)
    stage.finish()
    for device in model.devices.values():
        for name, consumed in device.binding.consumes.items():
            connection = stage.run(_connect, model, device, consumed)
            if connection is not None:
                device.connections[name] = connection
    stage.finish()
    signals.attach(model, stage)
    stage.finish()
    _prune(model)
    stage.run(_pins, model)
    stage.finish()
    _graph(model)
    for device in model.devices.values():
        for connection in device.connections.values():
            stage.run(_requirements, model, device, connection)
    stage.finish()
    _resources(model, stage)
    stage.finish()
    signals.check(model, stage)
    return model


# ----- recovery policy -------------------------------------------------------
# First backoff and cap (milliseconds), and attempts before giving up.
DEFAULT_RECOVERY = (100, 5000, 3)


def recovery_policy(node: Node) -> tuple[int, int, int]:
    """`auto_reset: off` or `auto_reset: {backoff: 100 ms, max: 5 s, attempts: 3}`
    -> (ms, ms, attempts)."""
    if isinstance(node, Scalar):
        if node.value != "off":
            raise error(node.location, "auto_reset is 'off' or {backoff: <time>, "
                        "max: <time>, attempts: <count>}")
        return (0, 0, 0)
    body = mapping(node, "recovery policy")
    values = list(DEFAULT_RECOVERY)
    for index, key in enumerate(("backoff", "max")):
        if key in body:
            spec = PropertySpec(key, "time", body.key(key).location)
            quantity = check(spec, body.get(key), None)
            ms = quantity.value * 1000
            if ms.denominator != 1 or ms < 1 or ms > 600000:
                raise error(body.get(key).location, f"auto_reset {key} must be whole "
                            "milliseconds from 1 ms to 10 min")
            values[index] = int(ms)
    if "attempts" in body:
        value = body.get("attempts")
        text = value.value if isinstance(value, Scalar) else ""
        if not text.isdigit() or not 1 <= int(text) <= 254:
            raise error(value.location, "auto_reset attempts must be a whole number "
                        "from 1 to 254")
        values[2] = int(text)
    for key, _ in body.entries:
        if key.value not in ("backoff", "max", "attempts"):
            raise error(key.location, f"unknown auto_reset key '{key.value}' "
                        "(backoff, max, attempts)")
    if values[0] > values[1]:
        raise error(body.location, "auto_reset backoff exceeds max")
    return (values[0], values[1], values[2])


# ----- check 2: schema -------------------------------------------------------
def _schema(node: DeviceNode, bindings: dict[str, Binding], path: str) -> Device:
    binding = bindings.get(node.compatible)
    if binding is None:
        raise error(node.compatible_node.location, f"no binding for compatible "
                    f"'{node.compatible}' in the scanned headers")
    problems: list[Diagnostic] = []
    properties: dict[str, object] = {}
    for name, entry in node.entries.items():
        if name == "renamed_from":  # identity metadata for io.lock (check 12)
            continue
        if name == "auto_reset":  # runtime recovery policy, checked below
            try:
                recovery_policy(entry.value)
            except IoError as problem:
                problems += problem.diagnostics
            continue
        if name in binding.properties:
            try:
                properties[name] = check(binding.properties[name], entry.value, None)
            except IoError as problem:
                problems += problem.diagnostics
        elif name not in binding.consumes:
            known = sorted(list(binding.properties) + list(binding.consumes))
            problems.append(Diagnostic(entry.defined, f"'{node.compatible}' has no property "
                                       f"or port '{name}' (known: {', '.join(known) or 'none'})",
                                       (Note(binding.location, "binding is here"),)))
    for name, spec in binding.properties.items():
        if name in properties:
            continue
        if spec.required:
            problems.append(Diagnostic(node.location, f"'{path}' is missing required property "
                                       f"'{name}'", (Note(spec.location, "declared here"),)))
        elif spec.has_default:
            properties[name] = spec.default
    for name, port in binding.consumes.items():
        if name not in node.entries and not port.optional:
            problems.append(Diagnostic(node.location, f"'{path}' must connect '{name}' "
                                       f"({port.interface})", (Note(port.location,
                                                                    "declared here"),)))
    if problems:
        raise IoError(problems)
    return Device(path, node, binding, properties)


def _capabilities_of(device: Device, interfaces: dict[str, Interface]) -> None:
    """Evaluate provided-port capabilities with the node's own properties."""
    for name, port in device.binding.provides.items():
        interface = interfaces[port.interface]
        values = {}
        for cap_name, value in port.capabilities.items():
            spec = interface.capabilities[cap_name]
            text = scalar(value).value
            if text.startswith("$") and text[1:] in device.properties:
                result = device.properties[text[1:]]
                values[cap_name] = _retype(spec, result, value)
            else:
                values[cap_name] = check(spec, value, _resolver(device))
        device.capabilities[name] = values


def _retype(spec: PropertySpec, value, node: Node):
    """A property used directly as a capability must have the capability's type."""
    kind = spec.type
    if kind in ("enum", "bool", "string") or kind == "int":
        expected = {"bool": bool, "int": int}.get(kind, str)
        if not isinstance(value, expected) or (kind == "int" and isinstance(value, bool)):
            raise error(node.location, f"capability needs {kind}, property is {show(value)}")
        if kind == "enum" and value not in spec.values:
            raise error(node.location, f"'{value}' is not one of: {', '.join(spec.values)}")
        return value
    dimension = table().quantity(kind)
    if not isinstance(value, Quantity) or value.dimension != dimension:
        raise error(node.location, f"capability needs {kind}, property is {show(value)}")
    return value


def _resolver(device: Device):
    def resolve(name: str, location: Location) -> Quantity:
        if name not in device.properties:
            raise error(location, f"unknown property '${name}'")
        value = device.properties[name]
        if isinstance(value, Quantity):
            return value
        if isinstance(value, (int, Fraction)) and not isinstance(value, bool):
            return Quantity(Fraction(value), tuple(0 for _ in table().base))
        raise error(location, f"'${name}' is {show(value)}, not a number")
    return resolve


def _count(model: Model, path: str, port: Provided) -> int | None:
    if port.count is None:
        return None
    device = model.devices[path]
    spec = PropertySpec("count", "int", port.location, minimum=0)
    return check(spec, port.count, _resolver(device))


# ----- check 4: typing -------------------------------------------------------
def _connect(model: Model, device: Device, consumed: Consumed) -> Connection:
    node = device.node
    interface = model.interfaces[consumed.interface]
    entry = node.entries.get(consumed.name)
    if entry is None:
        return Connection(device.path, consumed.name, consumed.interface, None, {},
                          node.location, "not connected")
    value = entry.value
    fields: dict[str, Node] = {}
    if isinstance(value, Mapping):
        source = value.get("from")
        if source is None:
            raise error(value.location, f"connection '{consumed.name}' needs 'from'")
        for key, item in value.entries:
            if key.value != "from":
                fields[key.value] = item
        reference = scalar(source, "reference")
    else:
        text = scalar(value, "connection").value
        reference = value
        if "@" in text:
            ref_text, _, key_text = text.partition("@")
            if interface.key is None:
                raise error(value.location, f"'{consumed.interface}' has no attachment key, "
                            "so '@' does not apply")
            column = value.location.column + len(ref_text) + 1
            column += len(key_text) - len(key_text.lstrip())
            fields[interface.key] = Scalar(Location(value.location.file, value.location.line,
                                                    column), key_text.strip())
            reference = Scalar(value.location, ref_text.strip())
    target = _resolve_reference(model, node.scope, reference, consumed, device.path)
    if target is None:
        return Connection(device.path, consumed.name, consumed.interface, None, {},
                          value.location, "optional parameter not supplied")
    if isinstance(target, str):  # absent provider, optional port
        return Connection(device.path, consumed.name, consumed.interface, None, {},
                          value.location, target)
    attachment = _attachment(model, device, consumed, interface, fields, value)
    return Connection(device.path, consumed.name, consumed.interface, target, attachment,
                      value.location)


def _resolve_reference(model: Model, scope: Scope, reference: Scalar, consumed: Consumed,
                       owner: str, line_wanted: bool = False):
    text = reference.value
    match = _REF.match(text)
    if not match:
        raise error(reference.location, f"invalid reference '{text}'")
    head, tail, index = match.group(1), match.group(2), match.group(3)
    if head.startswith("$"):
        name = head[1:]
        param = scope.params.get(name)
        if param is None:
            raise error(reference.location, f"unknown parameter '${name}'")
        if param.interface != consumed.interface and not line_wanted:
            provider_ok = param.interface in model.interfaces and consumed.interface in \
                model.interfaces[param.interface].satisfies
            if not provider_ok:
                raise error(reference.location, f"parameter '${name}' is {param.interface}, "
                            f"but '{consumed.name}' needs {consumed.interface}",
                            Note(param.location, "parameter declared here"))
        if name not in scope.arguments:
            if consumed.optional:
                return None
            raise error(reference.location, f"parameter '${name}' was not supplied, and "
                        f"'{consumed.name}' is required", Note(param.location, "declared here"))
        if tail or index:
            raise error(reference.location, "select ports or lines where the parameter is "
                        "supplied, not on '$name'")
        argument, outer = scope.arguments[name]
        return _resolve_reference(model, outer, scalar(argument, "reference"), consumed, owner,
                                  line_wanted)
    segments = [head] + [part for part in tail.split(".") if part]
    if segments[0] not in scope.labels:
        local = "component" if scope.prefix else "description"
        raise error(reference.location, f"unknown node '{segments[0]}' in this {local}"
                    + (" (components see only their own labels and parameters)"
                       if scope.prefix else ""))
    # Longest prefix of segments that names a node.
    for length in range(len(segments), 0, -1):
        path = scope.prefix + ".".join(segments[:length])
        if path in model.devices or path in model.description.removed:
            break
    else:
        raise error(reference.location, f"'{text}' does not name a node")
    if path in model.description.removed:
        removed = model.description.removed[path]
        if consumed.optional and not line_wanted:
            return f"provider '{path}' is absent ({removed.reason})"
        raise error(reference.location, f"'{path}' is not present in this build",
                    Note(removed.location, removed.reason))
    provider = model.devices[path]
    rest = segments[length:]
    if len(rest) > 1:
        raise error(reference.location, f"'{'.'.join(rest)}' is not a port of '{path}'")
    return _select_port(model, provider, rest[0] if rest else None,
                        int(index) if index is not None else None, consumed, reference,
                        line_wanted)


def _select_port(model: Model, provider: Device, name: str | None, index: int | None,
                 consumed: Consumed, reference: Scalar, line_wanted: bool) -> PortRef:
    wanted = "gpio" if line_wanted else consumed.interface
    ports = provider.binding.provides

    def fits(port: Provided) -> bool:
        return port.interface == wanted or wanted in model.interfaces[port.interface].satisfies

    line = None
    if name is not None and name in ports:
        port = ports[name]
    elif name is not None:
        named = [p for p in ports.values() if p.names and name in p.names]
        if not named:
            raise error(reference.location, f"'{provider.path}' has no port or line '{name}' "
                        f"(ports: {', '.join(ports) or 'none'})",
                        Note(provider.binding.location, "binding is here"))
        port, line = named[0], name
        if index is not None:
            raise error(reference.location, "a named line takes no index")
    else:
        candidates = [p for p in ports.values() if fits(p)]
        if len(candidates) != 1:
            choice = ", ".join(p.name for p in candidates) or "none"
            raise error(reference.location, f"'{provider.path}' provides "
                        f"{'no' if not candidates else 'several'} {wanted} ports ({choice}); "
                        "name one")
        port = candidates[0]
    if not fits(port):
        raise error(reference.location, f"'{provider.path}.{port.name}' is {port.interface}, "
                    f"but '{consumed.name}' needs {wanted}",
                    Note(consumed.location, "consumer port declared here"))
    is_lines = model.interfaces[port.interface].name == "gpio" or port.names or port.count
    if index is not None:
        count = _count(model, provider.path, port)
        if count is None:
            raise error(reference.location, f"'{provider.path}.{port.name}' is not indexed")
        if index >= count:
            raise error(reference.location, f"index {index} is out of range: "
                        f"'{provider.path}.{port.name}' has {count}")
    needs_line = consumed.interface in ("gpio", "gpio-in", "gpio-out") or line_wanted
    if needs_line and index is None and line is None and is_lines:
        raise error(reference.location, f"choose a line of '{provider.path}.{port.name}' "
                    "(for example port[0] or a pin name)")
    return PortRef(provider.path, port.name, index, line)


def _attachment(model: Model, device: Device, consumed: Consumed, interface: Interface,
                fields: dict[str, Node], value: Node) -> dict[str, object]:
    if consumed.whole:  # forwards any address: no attachment key
        if fields:
            raise error(next(iter(fields.values())).location, f"'{consumed.name}' takes the "
                        "whole bus; it has no attachment fields")
        return {}
    specs = dict(interface.attachment)
    specs.update(consumed.attachment)
    result: dict[str, object] = {}
    problems: list[Diagnostic] = []
    for name, node in fields.items():
        spec = specs.get(name)
        if spec is None:
            known = ", ".join(sorted(specs)) or "none"
            problems.append(Diagnostic(node.location, f"'{consumed.interface}' attachment has "
                                       f"no field '{name}' (fields: {known})"))
            continue
        try:
            typed = check(spec, node, None)
            if spec.type == "line":
                target = _resolve_reference(model, device.node.scope, scalar(node), consumed,
                                            device.path, line_wanted=True)
                device.claims.append(Claim("line", device.path, f"{consumed.name}.{name}",
                                           ("line",) + target.line_key(), node.location))
                typed = str(target)
            result[name] = typed
        except IoError as problem:
            problems += problem.diagnostics
    for name, spec in specs.items():
        if name in fields:
            continue
        if spec.required and name not in fields:
            problems.append(Diagnostic(value.location, f"'{consumed.name}' needs attachment "
                                       f"field '{name}'", (Note(spec.location, "declared here"),)))
        elif spec.has_default and name not in fields:
            result[name] = spec.default
    if problems:
        raise IoError(problems)
    return result


# ----- optional nodes --------------------------------------------------------
def _prune(model: Model) -> None:
    """Remove `optional: true` nodes that no present node uses, to a fixpoint.

    A board can describe every bus it has; only the buses an application
    uses are built, claim pins, and get generated members.
    """
    from .resolve import Removed
    while True:
        used = set()
        for device in model.devices.values():
            for connection in device.connections.values():
                if connection.provider is not None:
                    used.add(connection.provider.node)
            for claim in device.claims:
                used.add(claim.key[1])
        used |= {signal.channel.node for signal in model.signals.values()}
        unused = [path for path, device in model.devices.items()
                  if device.node.optional and path not in used]
        if not unused:
            return
        for path in unused:
            device = model.devices.pop(path)
            model.description.removed[path] = Removed(path, "optional and unused",
                                                      device.node.location)


# ----- pins and instances ----------------------------------------------------
def _pins(model: Model) -> None:
    roots = [device for device in model.devices.values() if device.binding.pins is not None]
    model.roots = [device.path for device in roots]
    problems: list[Diagnostic] = []
    for device in model.devices.values():
        for name, spec in device.binding.properties.items():
            if spec.type not in ("pin", "instance") or name not in device.properties:
                continue
            location = device.node.entries[name].value.location \
                if name in device.node.entries else device.node.location
            if len(roots) != 1:
                problems.append(Diagnostic(location, f"'{device.path}.{name}' names an MCU "
                                           f"{spec.type}, but the description has "
                                           f"{len(roots)} MCU nodes (expected exactly one)"))
                continue
            mcu = roots[0]
            value = device.properties[name]
            pool = mcu.binding.pins if spec.type == "pin" else mcu.binding.instances
            if value not in pool:
                problems.append(Diagnostic(location, f"{mcu.compatible} has no "
                                           f"{spec.type} '{value}'",
                                           (Note(mcu.binding.location, "binding is here"),)))
                continue
            if spec.type == "pin":
                ports = [p.name for p in mcu.binding.provides.values()
                         if p.names and value in p.names]
                key = ("pin", mcu.path, ports[0] if ports else "pins", value)
            else:
                key = ("instance", mcu.path, value)
            device.claims.append(Claim(spec.type, device.path, name, key, location))
    if problems:
        raise IoError(problems)


# ----- check 5: graph --------------------------------------------------------
def _graph(model: Model) -> None:
    depends: dict[str, list[str]] = {path: [] for path in model.devices}
    for consumer, provider, _ in model.edges():
        if provider not in depends[consumer]:
            depends[consumer].append(provider)
    # Cycles: report one, with its path.
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(path: str) -> None:
        state[path] = 1
        stack.append(path)
        for provider in depends[path]:
            if state.get(provider) == 1:
                cycle = stack[stack.index(provider):] + [provider]
                device = model.devices[cycle[0]]
                raise error(device.node.location, "dependency cycle: " + " → ".join(cycle),
                            *[Note(model.devices[p].node.location, f"'{p}' is here")
                              for p in cycle[1:-1]])
            if provider not in state:
                visit(provider)
        stack.pop()
        state[path] = 2

    for path in model.devices:
        if path not in state:
            visit(path)
    # A node the application builds from handles (a console) may have none
    # of its optional ports in a build; it is then empty, not floating.
    unrooted = [path for path, providers in depends.items()
                if not providers and path not in model.roots
                and not model.devices[path].binding.handles]
    if unrooted:
        raise IoError([Diagnostic(model.devices[path].node.location,
                                  f"'{path}' is not connected to the platform (it consumes "
                                  "nothing and names no MCU pin or instance)")
                       for path in unrooted])
    declared = list(model.devices)
    placed: list[str] = []
    remaining = set(declared)
    while remaining:
        ready = [path for path in declared if path in remaining
                 and all(provider in placed for provider in depends[path])]
        placed.append(ready[0])
        remaining.discard(ready[0])
    model.order = placed
    for index, path in enumerate(placed):
        model.devices[path].init_index = index


# ----- check 6: capabilities -------------------------------------------------
def _requirements(model: Model, device: Device, connection: Connection) -> None:
    if connection.provider is None:
        return
    consumed = device.binding.consumes[connection.port]
    provider = model.devices[connection.provider.node]
    provided = provider.binding.provides[connection.provider.port]
    interface = model.interfaces[provided.interface]
    capabilities = provider.capabilities.get(provided.name, {})
    problems = []
    for name, required in consumed.requires.items():
        requirement = model.interfaces[consumed.interface].requirements[name]
        spec = interface.capabilities.get(requirement.capability)
        where = Note(consumed.requires_nodes[name].location, "requirement declared here")
        if requirement.capability not in capabilities:
            problems.append(Diagnostic(connection.location, f"'{device.path}.{connection.port}' "
                                       f"requires {name} {requirement.relation} "
                                       f"{show(required)}, but '{connection.provider.node}."
                                       f"{provided.name}' does not declare "
                                       f"'{requirement.capability}'", (where,)))
            continue
        actual = capabilities[requirement.capability]
        if not _holds(spec, actual, requirement.relation, required):
            problems.append(Diagnostic(connection.location, f"'{device.path}.{connection.port}' "
                                       f"requires {requirement.capability} "
                                       f"{requirement.relation} {show(required)}; "
                                       f"'{connection.provider.node}.{provided.name}' has "
                                       f"{show(actual)}", (where,)))
    if problems:
        raise IoError(problems)


def _holds(spec: PropertySpec, actual, relation: str, required) -> bool:
    if spec.type == "enum":
        actual, required = spec.rank(actual), spec.rank(required)
    elif isinstance(actual, Quantity):
        actual, required = actual.value, required.value
    if relation == "==":
        return actual == required
    return actual <= required if relation == "<=" else actual >= required


# ----- check 7: resources ----------------------------------------------------
def _resources(model: Model, stage: _Stage) -> None:
    # Attachments per provided port.
    per_port: dict[tuple[str, str], list[tuple[Device, Connection]]] = {}
    per_line: dict[tuple, list[tuple[str, Location, bool, str]]] = {}
    for device in model.devices.values():
        for connection in device.connections.values():
            if connection.provider is None:
                continue
            per_port.setdefault((connection.provider.node, connection.provider.port),
                                []).append((device, connection))
            key = connection.provider.line_key()
            consumed = device.binding.consumes[connection.port]
            if key is not None:
                multiplicity = model.interfaces[consumed.interface].multiplicity
                per_line.setdefault(("line",) + key, []).append(
                    (f"{device.path}.{connection.port}", connection.location,
                     multiplicity == "shared_read" and consumed.shared, multiplicity))
        for claim in device.claims:
            key = claim.key if claim.kind != "pin" else ("line",) + claim.key[1:]
            per_line.setdefault(key, []).append((f"{device.path}.{claim.what}", claim.location,
                                                 False, "exclusive"))
    # Signals: inputs read shared (when every reader says so), outputs own the line.
    for signal in model.signals.values():
        key = signal.channel.line_key()
        if key is not None:
            reading = signal.direction == "in"
            per_line.setdefault(("line",) + key, []).append(
                (f"signal {signal.path}", signal.location, reading and signal.shared,
                 "shared_read" if reading else "exclusive"))
    for (node, port), users in per_port.items():
        provided = model.devices[node].binding.provides[port]
        interface = model.interfaces[provided.interface]
        if interface.capacity is not None:
            limit = model.devices[node].capabilities[port].get(interface.capacity)
            if limit is not None and len(users) > limit:
                names = ", ".join(device.path for device, _ in users)
                stage.add(error(users[limit][1].location,
                                f"'{node}.{port}' admits {limit} consumers "
                                f"({interface.capacity}), but {len(users)} use it: {names}",
                                Note(users[0][1].location, "first consumer here")))
        if interface.multiplicity == "multi_drop":
            keyed = [(d, c) for d, c in users if not d.binding.consumes[c.port].whole]
            whole = [c for d, c in users if d.binding.consumes[c.port].whole]
            for connection in whole[1:]:
                stage.add(error(connection.location, f"'{node}.{port}' is already taken as a "
                                "whole bus", Note(whole[0].location, "first taken here")))
            _distinct_keys(model, node, port, interface, keyed, stage)
        elif interface.multiplicity == "exclusive" and len(users) > 1 and \
                all(c.provider.line_key() is None for _, c in users):
            first = users[0][1]
            for _, connection in users[1:]:
                stage.add(error(connection.location, f"'{node}.{port}' admits one consumer",
                                Note(first.location, "already used here")))
    for key, users in per_line.items():
        if len(users) < 2:
            continue
        if all(shared for _, _, shared, _ in users):
            continue
        if key[0] == "line" and len(key) == 4:  # MCU pins by name, others by port.index
            what = f"{key[1]}.{key[3]}" if isinstance(key[3], str) else \
                f"{key[1]}.{key[2]}.{key[3]}"
        else:
            what = str(key[-1])
        first_name, first_location, _, _ = users[0]
        for name, location, shared, multiplicity in users[1:]:
            hint = " (every reader of a shared input must declare shared: true)" \
                if multiplicity == "shared_read" else ""
            stage.add(error(location, f"'{what}' is already used by '{first_name}'{hint}",
                            Note(first_location, "first used here")))


def _distinct_keys(model: Model, node: str, port: str, interface: Interface,
                   users: list[tuple[Device, Connection]], stage: _Stage) -> None:
    key = interface.key
    if interface.name == "i2c":
        spans = []
        for device, connection in users:
            consumed = device.binding.consumes[connection.port]
            start = connection.attachment[key]
            spans.append((start, start + consumed.span - 1, device, connection))
        spans.sort(key=lambda item: item[0])
        for (a0, a1, dev_a, con_a), (b0, b1, dev_b, con_b) in zip(spans, spans[1:]):
            if b0 <= a1:
                stage.add(error(con_b.location, f"I2C address 0x{b0:02x}"
                                + (f"-0x{b1:02x}" if b1 != b0 else "")
                                + f" on '{node}.{port}' overlaps '{dev_a.path}' "
                                f"(0x{a0:02x}" + (f"-0x{a1:02x}" if a1 != a0 else "") + ")",
                                Note(con_a.location, "first attached here")))
        return
    seen: dict[object, Connection] = {}
    for device, connection in users:
        value = connection.attachment.get(key)
        if value in seen:
            stage.add(error(connection.location, f"'{node}.{port}' already has a device with "
                            f"{key} {show(value)}", Note(seen[value].location,
                                                         "first attached here")))
        else:
            seen[value] = connection
