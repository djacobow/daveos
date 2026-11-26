"""Interfaces (lib/io/interfaces.yaml) and part bindings (*.binding.yaml).

A binding is the single source of truth for one node type: its properties,
the interfaces it consumes and provides, the capabilities it declares, and
the C++ driver the generator instantiates. Bindings live beside the code
they describe (decision D6) and are discovered from directories supplied by
the build, never from a global search path.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re

from .diagnostics import IoError, Location, Note, error
from .types import (PropertySpec, boolean, check, identifier, known_keys, mapping,
                    parse_spec, scalar, sequence)
from .units import ROOT
from .yaml_strict import Mapping, Node, Scalar, load_file

INTERFACES_FILE = ROOT / "lib/io/interfaces.yaml"
BINDING_FORMAT = "daveos-io-binding/1"
BINDING_SUFFIX = ".binding.yaml"
MULTIPLICITIES = ("multi_drop", "exclusive", "shared_read")
RELATIONS = ("<=", ">=", "==")
_COMPATIBLE = re.compile(r"[a-z0-9][a-z0-9-]*/[a-z0-9][a-z0-9._-]*$")
_REFERENCE = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)")
_PIN_RANGE = re.compile(r"P([A-Z])(\d{1,2})-P([A-Z])(\d{1,2})$")
_PIN = re.compile(r"P[A-Z]\d{1,2}$")


def display(path: Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


# ----- interfaces ------------------------------------------------------------
@dataclass
class Requirement:
    name: str
    capability: str
    relation: str
    location: Location


@dataclass
class Interface:
    name: str
    location: Location
    description: str
    multiplicity: str
    attachment: dict[str, PropertySpec]
    key: str | None
    capabilities: dict[str, PropertySpec]
    requirements: dict[str, Requirement]
    satisfies: list[str] = field(default_factory=list)


def load_interfaces(path: Path = INTERFACES_FILE) -> dict[str, Interface]:
    root = mapping(load_file(path, display(path)), "interfaces file")
    known_keys(root, ("schema", "interfaces"), "interfaces file")
    fmt = root.get("schema")
    if fmt is None or scalar(fmt).value != "daveos-io-interfaces/1":
        raise error(root.location, "interfaces file needs 'schema: daveos-io-interfaces/1'")
    result: dict[str, Interface] = {}
    for name, node in mapping(root.get("interfaces") or Mapping(root.location)).entries:
        body = mapping(node, f"interface '{name.value}'")
        known_keys(body, ("description", "multiplicity", "attachment", "key", "capabilities",
                          "requirements", "satisfies"), f"interface '{name.value}'")
        multiplicity = scalar(_need(body, "multiplicity")).value
        if multiplicity not in MULTIPLICITIES:
            raise error(body.get("multiplicity").location,
                        f"multiplicity must be one of: {', '.join(MULTIPLICITIES)}")
        attachment = _specs(body.get("attachment"))
        capabilities = _specs(body.get("capabilities"))
        key = None
        if "key" in body:
            key = scalar(body.get("key")).value
            if key not in attachment:
                raise error(body.get("key").location, f"key '{key}' is not an attachment field")
        if multiplicity == "multi_drop" and key is None:
            raise error(body.location, f"multi_drop interface '{name.value}' needs a key")
        requirements: dict[str, Requirement] = {}
        for req_name, req_node in mapping(body.get("requirements") or Mapping(body.location)).entries:
            req = mapping(req_node, "requirement")
            known_keys(req, ("capability", "relation"), f"requirement '{req_name.value}'")
            capability = scalar(_need(req, "capability")).value
            relation = scalar(_need(req, "relation")).value
            if capability not in capabilities:
                raise error(req.get("capability").location,
                            f"unknown capability '{capability}'")
            if relation not in RELATIONS:
                raise error(req.get("relation").location,
                            f"relation must be one of: {', '.join(RELATIONS)}")
            spec = capabilities[capability]
            if relation != "==" and spec.type in ("bool", "string"):
                raise error(req.get("relation").location,
                            f"relation '{relation}' does not apply to {spec.type}")
            requirements[req_name.value] = Requirement(req_name.value, capability, relation,
                                                       req_name.location)
        satisfies = [scalar(item).value for item in
                     sequence(body.get("satisfies")).items] if "satisfies" in body else []
        description = scalar(body.get("description")).value if "description" in body else ""
        result[name.value] = Interface(name.value, name.location, description, multiplicity,
                                       attachment, key, capabilities, requirements, satisfies)
    for interface in result.values():
        for other in interface.satisfies:
            if other not in result:
                raise error(interface.location, f"'{interface.name}' satisfies unknown "
                            f"interface '{other}'")
            for cap_name, cap in result[other].capabilities.items():
                mine = interface.capabilities.get(cap_name)
                if mine is None or mine.type != cap.type or mine.values != cap.values:
                    raise error(interface.location, f"'{interface.name}' cannot satisfy "
                                f"'{other}': capability '{cap_name}' differs")
    return result


def _need(node: Mapping, key: str) -> Node:
    value = node.get(key)
    if value is None:
        raise error(node.location, f"missing '{key}'")
    return value


def _specs(node: Node | None, extra_keys: set[str] = frozenset()) -> dict[str, PropertySpec]:
    if node is None:
        return {}
    return {name.value: parse_spec(name, value, extra_keys)
            for name, value in mapping(node).entries}


# ----- bindings --------------------------------------------------------------
@dataclass
class Driver:
    type: str
    header: str
    dependency: str | None
    location: Location


@dataclass
class Consumed:
    name: str
    interface: str
    location: Location
    optional: bool = False
    shared: bool = False
    span: int = 1
    without: list[str] = field(default_factory=list)
    attachment: dict[str, PropertySpec] = field(default_factory=dict)
    requires: dict[str, object] = field(default_factory=dict)
    requires_nodes: dict[str, Node] = field(default_factory=dict)


@dataclass
class Provided:
    name: str
    interface: str
    location: Location
    count: Node | None = None            # int expression; may use $properties
    names: list[str] | None = None       # named lines (MCU pins)
    capabilities: dict[str, Node] = field(default_factory=dict)  # evaluated per node


@dataclass
class Binding:
    compatible: str
    path: str
    location: Location
    description: str
    driver: Driver | None
    properties: dict[str, PropertySpec]
    consumes: dict[str, Consumed]
    provides: dict[str, Provided]
    pins: list[str] | None = None        # MCU resource table
    instances: list[str] | None = None


def load_binding(path: Path, interfaces: dict[str, Interface]) -> Binding:
    shown = display(path)
    root = mapping(load_file(path, shown), "binding")
    known_keys(root, ("binding", "compatible", "description", "driver", "properties",
                      "consumes", "provides", "resources"), "binding")
    fmt = root.get("binding")
    if fmt is None or scalar(fmt).value != BINDING_FORMAT:
        raise error(root.location, f"a binding starts with 'binding: {BINDING_FORMAT}'")
    compatible_node = _need(root, "compatible")
    compatible = scalar(compatible_node).value
    if not _COMPATIBLE.match(compatible):
        raise error(compatible_node.location, f"compatible '{compatible}' must look like "
                    "vendor/part (lowercase)")
    description = scalar(root.get("description")).value if "description" in root else ""
    driver = None
    if "driver" in root:
        body = mapping(root.get("driver"), "driver")
        known_keys(body, ("type", "header", "dependency"), "driver")
        driver = Driver(scalar(_need(body, "type")).value, scalar(_need(body, "header")).value,
                        scalar(body.get("dependency")).value if "dependency" in body else None,
                        body.location)
    properties = _specs(root.get("properties"))
    consumes = {name.value: _consumed(name, node, interfaces, properties)
                for name, node in mapping(root.get("consumes") or Mapping(root.location)).entries}
    provides = {name.value: _provided(name, node, interfaces, properties)
                for name, node in mapping(root.get("provides") or Mapping(root.location)).entries}
    for name in consumes:
        if name in provides or name in properties:
            raise error(root.location, f"port '{name}' clashes with another port or property")
    for name in provides:
        if name in properties:
            raise error(root.location, f"port '{name}' clashes with a property")
    pins = instances = None
    if "resources" in root:
        body = mapping(root.get("resources"), "resources")
        known_keys(body, ("pins", "instances"), "resources")
        pins = _pin_list(body.get("pins")) if "pins" in body else []
        instances = [identifier(item, "instance") for item in
                     sequence(body.get("instances")).items] if "instances" in body else []
        _unique(instances, body.get("instances"), "instance")
    return Binding(compatible, shown, compatible_node.location, description, driver,
                   properties, consumes, provides, pins, instances)


def _references(node: Node, properties: dict[str, PropertySpec], what: str) -> None:
    for match in _REFERENCE.finditer(scalar(node).value):
        if match.group(1) not in properties:
            raise error(node.location, f"{what} refers to unknown property '${match.group(1)}'")


def _consumed(name: Scalar, node: Node, interfaces, properties) -> Consumed:
    body = mapping(node, f"consumed port '{name.value}'")
    known_keys(body, ("interface", "optional", "shared", "span", "without", "attachment",
                      "requires", "description"), f"consumed port '{name.value}'")
    interface = _interface(body, interfaces)
    port = Consumed(name.value, interface.name, name.location)
    if "optional" in body:
        port.optional = boolean(body.get("optional"))
    if "without" in body:
        if not port.optional:
            raise error(body.key("without").location, "'without' needs 'optional: true'")
        port.without = [identifier(item, "feature") for item in sequence(body.get("without")).items]
    if "shared" in body:
        if interface.multiplicity != "shared_read":
            raise error(body.key("shared").location,
                        f"'shared' applies to shared_read interfaces, not '{interface.name}'")
        port.shared = boolean(body.get("shared"))
    if "span" in body:
        if interface.name != "i2c":
            raise error(body.key("span").location, "'span' applies to i2c attachments")
        port.span = check(PropertySpec("span", "int", body.key("span").location, minimum=1,
                                       maximum=120), body.get("span"), None)
    for field_name, narrow in mapping(body.get("attachment") or Mapping(body.location)).entries:
        base = interface.attachment.get(field_name.value)
        if base is None:
            raise error(field_name.location, f"'{interface.name}' has no attachment field "
                        f"'{field_name.value}'")
        port.attachment[field_name.value] = _narrow(base, field_name, narrow)
    for req_name, value in mapping(body.get("requires") or Mapping(body.location)).entries:
        requirement = interface.requirements.get(req_name.value)
        if requirement is None:
            known = ", ".join(sorted(interface.requirements)) or "none"
            raise error(req_name.location, f"'{interface.name}' has no requirement "
                        f"'{req_name.value}' (known: {known})")
        spec = interface.capabilities[requirement.capability]
        port.requires[req_name.value] = check(spec, value, None)
        port.requires_nodes[req_name.value] = value
    return port


def _narrow(base: PropertySpec, name: Scalar, node: Node) -> PropertySpec:
    body = mapping(node, f"attachment narrowing for '{name.value}'")
    known_keys(body, ("min", "max", "enum", "default"), f"attachment field '{name.value}'")
    spec = PropertySpec(base.name, base.type, name.location, base.description, base.required,
                        base.default, base.has_default, base.enum, base.values, base.minimum,
                        base.maximum)
    if "enum" in body:
        spec.enum = [check(base, item, None) for item in sequence(body.get("enum")).items]
    if "min" in body:
        spec.minimum = check(base, body.get("min"), None)
    if "max" in body:
        spec.maximum = check(base, body.get("max"), None)
    if "default" in body:
        spec.default = check(spec, body.get("default"), None)
        spec.has_default = True
        spec.required = False
    return spec


def _provided(name: Scalar, node: Node, interfaces, properties) -> Provided:
    body = mapping(node, f"provided port '{name.value}'")
    known_keys(body, ("interface", "count", "names", "capabilities", "description"),
               f"provided port '{name.value}'")
    interface = _interface(body, interfaces)
    port = Provided(name.value, interface.name, name.location)
    if "count" in body and "names" in body:
        raise error(body.key("names").location, "use either 'count' or 'names'")
    if "count" in body:
        _references(body.get("count"), properties, "count")
        port.count = body.get("count")
    if "names" in body:
        port.names = _pin_list(body.get("names"))
    for cap_name, value in mapping(body.get("capabilities") or Mapping(body.location)).entries:
        spec = interface.capabilities.get(cap_name.value)
        if spec is None:
            known = ", ".join(sorted(interface.capabilities)) or "none"
            raise error(cap_name.location, f"'{interface.name}' has no capability "
                        f"'{cap_name.value}' (known: {known})")
        _references(value, properties, "capability")
        if "$" not in scalar(value).value:
            check(spec, value, None)  # literal: type-check now
        port.capabilities[cap_name.value] = value
    return port


def _interface(body: Mapping, interfaces) -> Interface:
    node = _need(body, "interface")
    name = scalar(node).value
    if name not in interfaces:
        raise error(node.location, f"unknown interface '{name}' (known: "
                    f"{', '.join(sorted(interfaces))})")
    return interfaces[name]


def _pin_list(node: Node) -> list[str]:
    pins: list[str] = []
    for item in sequence(node, "list of pins").items:
        text = scalar(item).value
        match = _PIN_RANGE.match(text)
        if match:
            first_port, first, last_port, last = match.groups()
            if first_port != last_port or int(first) > int(last):
                raise error(item.location, f"pin range '{text}' must stay within one port")
            pins += [f"P{first_port}{n}" for n in range(int(first), int(last) + 1)]
        elif _PIN.match(text):
            pins.append(text)
        else:
            raise error(item.location, f"invalid pin '{text}' (expected PB8 or PA0-PA15)")
    _unique(pins, node, "pin")
    return pins


def _unique(values: list[str], node: Node, what: str) -> None:
    seen = set()
    for value in values:
        if value in seen:
            raise error(node.location, f"duplicate {what} '{value}'")
        seen.add(value)


def discover(directories: list[Path], interfaces: dict[str, Interface]) -> dict[str, Binding]:
    """Load every *.binding.yaml directly inside the given directories."""
    found: dict[str, Binding] = {}
    problems = []
    for directory in directories:
        directory = Path(directory)
        if not directory.is_dir():
            raise error(None, f"binding directory not found: {display(directory)}")
        for path in sorted(directory.glob("*" + BINDING_SUFFIX)):
            try:
                binding = load_binding(path, interfaces)
            except IoError as problem:
                problems += problem.diagnostics
                continue
            if binding.compatible in found:
                first = found[binding.compatible]
                problems.append(error(binding.location, f"duplicate compatible "
                                      f"'{binding.compatible}'",
                                      Note(first.location, "first defined here")).diagnostics[0])
                continue
            found[binding.compatible] = binding
    if problems:
        raise IoError(problems)
    return found
