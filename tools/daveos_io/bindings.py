"""Interfaces (lib/io/interfaces.yaml) and part bindings.

A binding is the single source of truth for one node type: its properties,
the interfaces it consumes and provides, the capabilities it declares, and
the C++ driver the generator instantiates. It is YAML embedded in a block
comment in the C++ header it describes (decision D6), so the two cannot be
separated:

    // clang-format off
    /* daveos-io-binding/1
    compatible: microchip/mcp3425
    ...
    */
    // clang-format on

The opening line is the magic marker and format version; YAML lines start
at column 1; `*/` closes the block on a line of its own. The clang-format
guards are required, because clang-format reflows long comment lines. A
header may hold several bindings. Bindings are discovered by scanning the
headers in directories supplied by the build, never a global search path.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re

from .diagnostics import IoError, Location, Note, error
from .types import (PropertySpec, boolean, check, identifier, known_keys, mapping,
                    parse_spec, scalar, sequence)
from .units import ROOT
from .yaml_strict import Mapping, Node, Scalar, load_file, loads

INTERFACES_FILE = ROOT / "lib/io/interfaces.yaml"
BINDING_FORMAT = "daveos-io-binding/1"
BINDING_MARKER = "/* " + BINDING_FORMAT
HEADER_SUFFIXES = (".h", ".hpp")
GUARD_OFF, GUARD_ON = "// clang-format off", "// clang-format on"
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
    # An int capability bounding how many consumers one provided port admits.
    capacity: str | None = None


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
                          "requirements", "satisfies", "capacity"), f"interface '{name.value}'")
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
        capacity = None
        if "capacity" in body:
            capacity = scalar(body.get("capacity")).value
            if capacity not in capabilities or capabilities[capacity].type != "int":
                raise error(body.get("capacity").location,
                            f"capacity '{capacity}' must name an int capability")
        result[name.value] = Interface(name.value, name.location, description, multiplicity,
                                       attachment, key, capabilities, requirements, satisfies,
                                       capacity)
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
    init: str | None = None              # brace-initializer template for generated members
    includes: list[str] = field(default_factory=list)


@dataclass
class Consumed:
    name: str
    interface: str
    location: Location
    optional: bool = False
    shared: bool = False
    whole: bool = False                  # a multi_drop bus as a whole (no key)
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
    handles: bool = False                # emit <path>_ports for a hand-built module


def extract_blocks(path: Path) -> list[tuple[int, str]]:
    """(first YAML line number, YAML text) for each binding block in a header."""
    shown = display(path)
    try:
        lines = Path(path).read_text(encoding="utf-8").split("\n")
    except (OSError, UnicodeDecodeError) as problem:
        raise error(None, f"cannot read {shown}: {problem}") from None
    blocks = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if "daveos-io-binding" not in line:
            index += 1
            continue
        here = Location(shown, index + 1, 1)
        if line.rstrip() != BINDING_MARKER:
            raise error(here, f"malformed binding marker; the block must open with a line "
                        f"that is exactly '{BINDING_MARKER}'")
        previous = index - 1
        while previous >= 0 and not lines[previous].strip():
            previous -= 1
        if previous < 0 or lines[previous].strip() != GUARD_OFF:
            raise error(here, f"a binding block must follow '{GUARD_OFF}' (clang-format would "
                        "reflow the YAML)")
        end = index + 1
        while end < len(lines) and lines[end].rstrip() != "*/":
            if "*/" in lines[end]:
                raise error(Location(shown, end + 1, lines[end].index("*/") + 1),
                            "'*/' must be alone on the line that closes a binding block")
            end += 1
        if end >= len(lines):
            raise error(here, "unterminated binding block (expected '*/' on its own line)")
        following = end + 1
        while following < len(lines) and not lines[following].strip():
            following += 1
        if following >= len(lines) or lines[following].strip() != GUARD_ON:
            raise error(Location(shown, end + 1, 1), f"a binding block must be followed by "
                        f"'{GUARD_ON}'")
        blocks.append((index + 2, "\n".join(lines[index + 1:end]) + "\n"))
        index = end + 1
    return blocks


def header_include(path: Path) -> str:
    """The #include spelling: relative to lib/ for libraries, else the repository."""
    resolved = Path(path).resolve()
    for base in (ROOT / "lib", ROOT):
        try:
            return str(resolved.relative_to(base))
        except ValueError:
            continue
    return str(path)


def load_header(path: Path, interfaces: dict[str, Interface]) -> list[Binding]:
    """Every binding embedded in one header."""
    return [load_binding_text(text, display(path), first_line, interfaces, header_include(path))
            for first_line, text in extract_blocks(path)]


def load_binding_text(text: str, shown: str, first_line: int,
                      interfaces: dict[str, Interface], header: str) -> Binding:
    # Leading newlines make parser line numbers equal the header's.
    root = mapping(loads("\n" * (first_line - 1) + text, shown), "binding")
    return load_binding_mapping(root, shown, interfaces, header)


CHIP_FORMAT = "daveos-chip/1"


def is_chip_description(path: Path) -> bool:
    """A targets/chips description, whose `io` section is an MCU binding."""
    return path.suffix == ".yaml" and f"schema: {CHIP_FORMAT}" in path.read_text(encoding="utf-8")


def load_chip(path: Path, interfaces: dict[str, Interface]) -> list[Binding]:
    """The MCU binding of a chip description (targets/chips, docs/design/targets.md):
    `io` gives the compatible, driver and GPIO capabilities, `pins` the named
    lines and `peripherals` the instances. A chip without `io` has no binding."""
    shown = display(path)
    root = mapping(load_file(path, shown), "chip description")
    io = root.get("io")
    if io is None:
        return []
    io = mapping(io, "chip io section")
    known_keys(io, ("compatible", "driver", "gpio"), "chip io section")
    for key in ("pins", "peripherals"):
        if key not in root:
            raise error(root.location, f"a chip with an io section needs '{key}'")
    at = io.location

    def key(name: str) -> Scalar:
        return Scalar(at, name)

    gpio = Mapping(at, [(key("interface"), Scalar(at, "gpio")), (key("names"), root.get("pins")),
                        (key("capabilities"), _need(io, "gpio"))])
    entries = [(key("compatible"), _need(io, "compatible")),
               (key("description"), Scalar(at, f"{path.stem} pins and peripheral instances "
                                               f"({shown}).")),
               (key("driver"), _need(io, "driver")),
               (key("resources"), Mapping(at, [(key("pins"), root.get("pins")),
                                               (key("instances"), root.get("peripherals"))])),
               (key("provides"), Mapping(at, [(key("gpio"), gpio)]))]
    return [load_binding_mapping(Mapping(root.location, entries), shown, interfaces, "")]


def load_binding_mapping(root: Mapping, shown: str, interfaces: dict[str, Interface],
                         header: str) -> Binding:
    known_keys(root, ("compatible", "description", "driver", "properties",
                      "consumes", "provides", "resources", "handles"), "binding")
    compatible_node = _need(root, "compatible")
    compatible = scalar(compatible_node).value
    if not _COMPATIBLE.match(compatible):
        raise error(compatible_node.location, f"compatible '{compatible}' must look like "
                    "vendor/part (lowercase)")
    properties = _specs(root.get("properties"))
    description = scalar(root.get("description")).value if "description" in root else ""
    driver = None
    if "driver" in root:
        body = mapping(root.get("driver"), "driver")
        known_keys(body, ("type", "header", "dependency", "init", "includes"), "driver")
        header_name = scalar(body.get("header")).value if "header" in body else header
        driver = Driver(scalar(_need(body, "type")).value, header_name,
                        scalar(body.get("dependency")).value if "dependency" in body else None,
                        body.location)
        if "init" in body:
            driver.init = scalar(body.get("init")).value
        if "includes" in body:
            driver.includes = [scalar(item).value for item in sequence(body.get("includes")).items]
        for template in (driver.type, driver.init or ""):
            for match in re.finditer(r"\$([a-z_][a-z0-9_]*)(?:\.([a-z_]+))?", template):
                name, attribute = match.group(1), match.group(2)
                if attribute is None and name not in properties and name not in ("path",):
                    raise error(body.location, f"driver template uses unknown property '${name}'")
                if attribute is not None and attribute not in (
                        "count", "size", "table", "device", "bus", "port", "index",
                        "provider", "type", "slot"):
                    raise error(body.location, f"driver template '${name}.{attribute}': use "
                                ".count, .size, .table, .device, .bus, .port, .index, "
                                ".provider, .type or .slot")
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
    binding = Binding(compatible, shown, compatible_node.location, description, driver,
                      properties, consumes, provides, pins, instances)
    if "handles" in root:
        binding.handles = boolean(root.get("handles"))
        if binding.handles and driver is not None:
            raise error(root.key("handles").location, "'handles' is for bindings without a "
                        "driver (a module the application builds from the handles)")
    return binding


def _references(node: Node, properties: dict[str, PropertySpec], what: str) -> None:
    for match in _REFERENCE.finditer(scalar(node).value):
        if match.group(1) not in properties:
            raise error(node.location, f"{what} refers to unknown property '${match.group(1)}'")


def _consumed(name: Scalar, node: Node, interfaces, properties) -> Consumed:
    body = mapping(node, f"consumed port '{name.value}'")
    known_keys(body, ("interface", "optional", "shared", "whole", "span", "without",
                      "attachment", "requires", "description"), f"consumed port '{name.value}'")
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
    if "whole" in body:
        if interface.multiplicity != "multi_drop" or "attachment" in body or "span" in body:
            raise error(body.key("whole").location, "'whole' takes a multi_drop bus as a "
                        "whole, with no attachment or span")
        port.whole = boolean(body.get("whole"))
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
    """Load every binding embedded in headers directly inside the given directories,
    and the MCU bindings of chip descriptions there (targets/chips)."""
    found: dict[str, Binding] = {}
    problems = []
    for directory in directories:
        directory = Path(directory)
        if not directory.is_dir():
            raise error(None, f"binding directory not found: {display(directory)}")
        headers = sorted(path for path in directory.iterdir() if path.is_file() and (
            path.suffix in HEADER_SUFFIXES or is_chip_description(path)))
        for path in headers:
            try:
                bindings = (load_chip(path, interfaces) if path.suffix == ".yaml"
                            else load_header(path, interfaces))
            except IoError as problem:
                problems += problem.diagnostics
                continue
            for binding in bindings:
                if binding.compatible in found:
                    first = found[binding.compatible]
                    problems.append(error(binding.location, f"duplicate compatible "
                                          f"'{binding.compatible}'",
                                          Note(first.location,
                                               "first defined here")).diagnostics[0])
                    continue
                found[binding.compatible] = binding
    if problems:
        raise IoError(problems)
    return found


def repository_dirs(chip: str | None = None) -> list[Path]:
    """The repository's binding directories (lib/io/bindings.txt). MCU bindings
    come from targets/chips, which the list includes; `chip` is ignored and
    kept for callers that still name a family."""
    root = Path(__file__).resolve().parents[2]
    lines = (root / "lib/io/bindings.txt").read_text(encoding="utf-8").splitlines()
    return [root / line.strip() for line in lines if line.strip() and not line.startswith("#")]
