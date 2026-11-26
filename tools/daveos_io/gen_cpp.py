"""C++ generation from a checked model (io.hpp).

Following fundamentals F5, the output holds declarations and constant data
only (no function bodies):

    namespace <ns>::gen {
      inline constexpr std::size_t kAdc0Bus = 0;          // consumer indexes
      inline constexpr std::array<daveos::io::NodeInfo, 5> kNodes{...};
      struct Io {                                          // an aggregate
        using I2c1 = <driver type>;
        Platform& platform;
        I2c1 i2c1{<driver init>};                          // provider-first
        daveos::io::Runtime<Event, Platform, I2c1> runtime{"io", kNodes, kEdges, platform, i2c1};
      };
    }

An application holds `gen::Io io{platform};` and registers `io.runtime`.
Members exist only for nodes whose binding names a driver with an `init`
template; `Event` and `Platform` resolve in the application's namespace.

Driver templates substitute:
    $property     the node's property as a C++ literal (quantities as integers
                  in SI units, e.g. 80 kHz -> 80000; symbols as written)
    $port.count   number of consumers attached to a provided port
    $port.table   their attachment keys in index order, e.g. {0x68}, {0x3c}
    $pin.port     for a pin property, its port letter (PB8 -> B)
    $pin.index    for a pin property, its index (PB8 -> 8)
    $port.device  for a consumed port, the handle from the provider member:
                  I2c4::device<kExp0Bus>(i2c4), Mcu::line<'E', 11>() for a
                  named MCU line, exp0.pin(8) for an indexed line
    $path         the node path as a string literal
"""
from __future__ import annotations

from fractions import Fraction
import re

from .diagnostics import error
from .model import DEFAULT_RECOVERY, Model, recovery_policy
from .provenance import header, inputs
from .units import Quantity

_TEMPLATE = re.compile(r"\$([a-z_][a-z0-9_]*)(?:\.([a-z_]+))?")


def camel(path: str) -> str:
    return "".join(part[:1].upper() + part[1:] for part in re.split(r"[._]", path) if part)


def identifier(path: str) -> str:
    return path.replace(".", "_")


def literal(value, location) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, Fraction):
        if value.denominator != 1:
            raise error(location, f"{value} is not an integer; C++ templates need integers")
        return str(value.numerator)
    if isinstance(value, Quantity):
        if value.value.denominator != 1:
            raise error(location, f"{float(value.value):g} (SI) is not an integer; express "
                        "the property so its SI value is whole")
        return str(value.value.numerator)
    return str(value)


def attachments(model: Model, node: str, port: str) -> list[tuple[str, str, object]]:
    """(consumer path, consumer port, key value) in index order: consumer init order."""
    result = []
    for path in model.order:
        for connection in model.devices[path].connections.values():
            provider = connection.provider
            if provider and provider.node == node and provider.port == port:
                interface = model.interfaces[model.devices[node].binding.provides[port].interface]
                key = connection.attachment.get(interface.key) if interface.key else None
                result.append((path, connection.port, key))
    return result


def _key(value) -> str:
    if isinstance(value, int) and not isinstance(value, bool):
        return f"{{0x{value:02x}}}"
    return "{" + str(value) + "}"


def substitute(model: Model, path: str, template: str) -> str:
    device = model.devices[path]
    location = device.binding.driver.location

    def replace(match: re.Match) -> str:
        name, attribute = match.group(1), match.group(2)
        if attribute is None:
            if name == "path":
                return '"' + path + '"'
            return literal(device.properties[name], location)
        if attribute == "device":
            return _device_handle(model, path, name, location)
        if attribute in ("port", "index"):
            spec = device.binding.properties.get(name)
            if spec is None or spec.type != "pin":
                raise error(location, f"'${name}.{attribute}' needs a pin property")
            pin = device.properties[name]  # e.g. PB8
            return pin[1] if attribute == "port" else str(int(pin[2:]))
        if name not in device.binding.provides:
            raise error(location, f"driver template names unknown port '{name}'")
        users = attachments(model, path, name)
        if attribute == "count":
            if not users:
                raise error(device.node.location, f"'{path}.{name}' has no attached devices, "
                            "but its driver needs at least one; gate the node with when:")
            return str(len(users))
        return ", ".join(_key(key) for _, _, key in users)

    return _TEMPLATE.sub(replace, template)


def _device_handle(model: Model, path: str, port: str, location) -> str:
    """`$port.device`: the handle a consumer gets from its provider member."""
    device = model.devices[path]
    if port not in device.binding.consumes:
        raise error(location, f"driver template names unknown consumed port '{port}'")
    connection = device.connections.get(port)
    if connection is None or connection.provider is None:
        raise error(device.node.location, f"'{path}.{port}' is not connected, but its driver "
                    "needs it")
    target = connection.provider
    provider = target.node
    driver = model.devices[provider].binding.driver
    if driver is None or driver.init is None:
        raise error(device.node.location, f"'{path}.{port}' is connected to '{provider}', "
                    "which has no generated C++ object to take a handle from")
    if target.line is not None:  # a named MCU line, e.g. PE11
        return f"{camel(provider)}::line<'{target.line[1]}', {int(target.line[2:])}>()"
    if target.index is not None:  # an indexed line, e.g. an expander pin
        return f"{identifier(provider)}.pin({target.index})"
    return (f"{camel(provider)}::device<k{camel(path)}{camel(port)}>"
            f"({identifier(provider)})")


def generate(model: Model, ids: dict[str, int], namespace: str, lock_path: str | None) -> str:
    members = [path for path in model.order
               if model.devices[path].binding.driver is not None
               and model.devices[path].binding.driver.init is not None]
    used = inputs(model) + ([lock_path] if lock_path else [])
    out = [header("cpp", sorted(used), "//"), "#pragma once\n\n",
           "#include <array>\n#include <cstddef>\n\n",
           '#include "io/runtime.hpp"\n']
    includes: list[str] = []
    for path in members:
        driver = model.devices[path].binding.driver
        for name in [driver.header] + driver.includes:
            if name not in includes:
                includes.append(name)
    for name in model.description.headers + includes:
        out.append(f'#include "{name}"\n')
    out.append(f"\nnamespace {namespace}::gen {{\n\n")
    out.append("  // Device index of each consumer on its provider (attachment order).\n")
    for path in members:
        for port in model.devices[path].binding.provides:
            for index, (consumer, consumer_port, key) in enumerate(attachments(model, path, port)):
                shown = f" @ 0x{key:02x}" if isinstance(key, int) else ""
                out.append(f"  inline constexpr std::size_t k{camel(consumer)}"
                           f"{camel(consumer_port)} = {index};  // {path}.{port}{shown}\n")
    out.append("\n  // Every node present in this build, in init order.\n")
    out.append(f"  inline constexpr std::array<daveos::io::NodeInfo, {len(model.order)}> "
               "kNodes{{\n")
    for path in model.order:
        device = model.devices[path]
        member = str(members.index(path)) if path in members else \
            "daveos::io::NodeInfo::kNoMember"
        entry = device.node.entries.get("auto_reset")
        backoff, cap = recovery_policy(entry.value) if entry else DEFAULT_RECOVERY
        out.append(f'      {{"{path}", "{device.compatible}", {ids.get(path, 0)}, {member}, '
                   f'{backoff}, {cap}}},\n')
    out.append("  }};\n\n")
    edges = sorted({(members.index(path), members.index(connection.provider.node))
                    for path in members
                    for connection in model.devices[path].connections.values()
                    if connection.provider and connection.provider.node in members})
    out.append("  // Member dependencies (consumer, provider), for readiness propagation.\n")
    out.append(f"  inline constexpr std::array<daveos::io::Edge, {len(edges)}> kEdges{{{{")
    out.append("".join(f"{{{c}, {p}}}, " for c, p in edges).rstrip(", ") + "}};\n\n")
    out.append("  // Hold one in the application (`gen::Io io{platform};`) and register\n"
               "  // `io.runtime`. Members are declared provider-first.\n")
    out.append("  struct Io {\n")
    for path in members:
        out.append(f"    using {camel(path)} = "
                   f"{substitute(model, path, model.devices[path].binding.driver.type)};\n")
    out.append("\n    Platform& platform;\n")
    for path in members:
        init = substitute(model, path, model.devices[path].binding.driver.init)
        out.append(f"    {camel(path)} {identifier(path)}{init};\n")
    types = "".join(f", {camel(path)}" for path in members)
    names = "".join(f", {identifier(path)}" for path in members)
    out.append(f"    daveos::io::Runtime<Event, Platform{types}> runtime{{\"io\", kNodes, kEdges, "
               f"platform{names}}};\n")
    out.append("  };\n\n")
    out.append(f"}}  // namespace {namespace}::gen\n")
    return "".join(out)
