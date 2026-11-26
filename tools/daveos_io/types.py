"""Property specifications and typed value checking.

A property spec (in a binding, an interface attachment or capability) is a
mapping such as `{type: frequency, default: 100 kHz, max: 1 MHz}`. Values are
checked against it and converted to Python values:

    int        -> int          (dimensionless integer expression)
    number     -> Fraction     (dimensionless expression)
    bool       -> bool         ('true' or 'false' only)
    string     -> str
    enum       -> str          (one of `values`, which are ordered)
    pin        -> str          (MCU pin name such as PB8; checked against the MCU later)
    instance   -> str          (peripheral instance name such as I2C1)
    line       -> str          (a line reference such as mcu.PD14 or exp.gpio[3])
    <quantity> -> Quantity     (any name in lib/io/units.yaml `quantities`)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
import re
from typing import Any

from .diagnostics import Location, Note, error
from .expr import Resolver, evaluate
from .units import Quantity, format_quantity, table
from .yaml_strict import Mapping, Node, Scalar, Sequence

SIMPLE_TYPES = ("int", "number", "bool", "string", "enum", "pin", "instance", "line")
SPEC_KEYS = {"type", "description", "default", "enum", "values", "min", "max", "required",
             "difference"}
_PIN = re.compile(r"P[A-Z]\d{1,2}$")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*$")
_LINE = re.compile(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*(\[\d+\])?(\.[A-Za-z][A-Za-z0-9_]*)?$")


@dataclass
class PropertySpec:
    name: str
    type: str
    location: Location
    description: str = ""
    required: bool = False
    default: Any = None
    has_default: bool = False
    enum: list[Any] | None = None       # allowed values (typed)
    values: list[str] | None = None     # for type enum: ordered symbols
    minimum: Any = None
    maximum: Any = None
    difference: bool = False            # affine quantities read as differences
    extra: dict[str, Node] = field(default_factory=dict)

    def rank(self, value: str) -> int:
        """Position of an enum symbol; enum values are ordered weakest first."""
        assert self.values is not None
        return self.values.index(value)


def scalar(node: Node, what: str = "value") -> Scalar:
    if not isinstance(node, Scalar):
        raise error(node.location, f"expected a scalar {what}")
    return node


def mapping(node: Node, what: str = "mapping") -> Mapping:
    if not isinstance(node, Mapping):
        raise error(node.location, f"expected a {what}")
    return node


def sequence(node: Node, what: str = "list") -> Sequence:
    if not isinstance(node, Sequence):
        raise error(node.location, f"expected a {what}")
    return node


def known_keys(node: Mapping, allowed: set[str] | tuple[str, ...], what: str) -> None:
    for key, _ in node.entries:
        if key.value not in allowed:
            choices = ", ".join(sorted(allowed))
            raise error(key.location, f"unknown key '{key.value}' in {what} "
                        f"(expected one of: {choices})")


def boolean(node: Node) -> bool:
    text = scalar(node).value
    if text not in ("true", "false"):
        raise error(node.location, f"expected true or false, got '{text}'")
    return text == "true"


def identifier(node: Node, what: str = "name") -> str:
    text = scalar(node).value
    if not _IDENT.match(text):
        raise error(node.location, f"invalid {what} '{text}'")
    return text


def parse_spec(name: Scalar, node: Node, extra_keys: set[str] = frozenset()) -> PropertySpec:
    """Parse a property spec; `extra_keys` are allowed and kept unparsed."""
    body = mapping(node, f"property spec for '{name.value}'")
    known_keys(body, SPEC_KEYS | set(extra_keys), f"property '{name.value}'")
    type_node = body.get("type")
    if type_node is None:
        raise error(body.location, f"property '{name.value}' has no type")
    type_name = scalar(type_node).value
    if type_name not in SIMPLE_TYPES and table().quantity(type_name) is None:
        raise error(type_node.location, f"unknown type '{type_name}'")
    spec = PropertySpec(name.value, type_name, name.location)
    if "description" in body:
        spec.description = scalar(body.get("description")).value
    if "required" in body:
        spec.required = boolean(body.get("required"))
    if "difference" in body:
        if table().quantity(type_name) is None:
            raise error(body.get("difference").location, "'difference' applies to quantities")
        spec.difference = boolean(body.get("difference"))
    if type_name == "enum":
        values = body.get("values")
        if values is None:
            raise error(body.location, f"enum property '{name.value}' needs 'values'")
        spec.values = []
        for item in sequence(values, "list of enum values").items:
            symbol = identifier(item, "enum value")
            if symbol in spec.values:
                raise error(item.location, f"duplicate enum value '{symbol}'")
            spec.values.append(symbol)
        if not spec.values:
            raise error(values.location, "enum needs at least one value")
    elif "values" in body:
        raise error(body.key("values").location, "'values' applies to type enum; "
                    "use 'enum' to restrict other types")
    if "enum" in body:
        if type_name in ("enum", "bool"):
            raise error(body.key("enum").location, f"'enum' does not apply to type {type_name}")
        spec.enum = [check(spec, item, None, constrained=False)
                     for item in sequence(body.get("enum")).items]
    for key, attribute in (("min", "minimum"), ("max", "maximum")):
        if key in body:
            if type_name in ("bool", "string", "enum", "pin", "instance", "line"):
                raise error(body.key(key).location, f"'{key}' does not apply to type {type_name}")
            setattr(spec, attribute, check(spec, body.get(key), None, constrained=False))
    if spec.minimum is not None and spec.maximum is not None and \
            _magnitude(spec.minimum) > _magnitude(spec.maximum):
        raise error(body.key("min").location, "min exceeds max")
    if "default" in body:
        if spec.required:
            raise error(body.key("default").location, "a required property has no default")
        spec.default = check(spec, body.get("default"), None)
        spec.has_default = True
    for key in extra_keys:
        if key in body:
            spec.extra[key] = body.get(key)
    return spec


def _magnitude(value):
    return value.value if isinstance(value, Quantity) else value


def check(spec: PropertySpec, node: Node, resolve: Resolver | None,
          constrained: bool = True):
    """Check `node` against `spec` and return the typed Python value."""
    kind = spec.type
    if kind in ("string", "pin", "instance", "line", "enum", "bool"):
        text = scalar(node).value
        if kind == "bool":
            value = boolean(node)
        elif kind == "enum":
            if text not in spec.values:
                raise error(node.location, f"'{text}' is not one of: {', '.join(spec.values)}")
            value = text
        elif kind == "pin" and not _PIN.match(text):
            raise error(node.location, f"invalid pin name '{text}' (expected e.g. PB8)")
        elif kind == "instance" and not _IDENT.match(text):
            raise error(node.location, f"invalid peripheral instance '{text}'")
        elif kind == "line" and not _LINE.match(text):
            raise error(node.location, f"invalid line reference '{text}' "
                        "(expected e.g. mcu.PD14 or exp.gpio[3])")
        else:
            value = text
    else:
        text = scalar(node, "expression").value
        quantity = evaluate(text, node.location, resolve)
        if kind in ("int", "number"):
            if not quantity.dimensionless():
                raise error(node.location, f"expected a plain number, got "
                            f"{table().describe(quantity.dimension)}")
            value = quantity.value
            if kind == "int":
                if value.denominator != 1:
                    raise error(node.location, f"expected an integer, got {value}")
                value = int(value)
        else:
            expected = table().quantity(kind)
            if spec.difference:
                quantity = table().as_difference(quantity)
            if quantity.dimension != expected:
                raise error(node.location, f"expected {kind}, got "
                            f"{table().describe(quantity.dimension)}")
            value = Quantity(quantity.value, quantity.dimension)
    if constrained:
        _constrain(spec, node, value)
    return value


def _constrain(spec: PropertySpec, node: Node, value) -> None:
    if spec.enum is not None and value not in spec.enum:
        shown = ", ".join(_show(item) for item in spec.enum)
        raise error(node.location, f"{_show(value)} is not one of: {shown}",
                    Note(spec.location, f"'{spec.name}' is declared here"))
    if spec.minimum is not None and _magnitude(value) < _magnitude(spec.minimum):
        raise error(node.location, f"{_show(value)} is below the minimum {_show(spec.minimum)}",
                    Note(spec.location, f"'{spec.name}' is declared here"))
    if spec.maximum is not None and _magnitude(value) > _magnitude(spec.maximum):
        raise error(node.location, f"{_show(value)} exceeds the maximum {_show(spec.maximum)}",
                    Note(spec.location, f"'{spec.name}' is declared here"))


def _show(value) -> str:
    if isinstance(value, Quantity):
        return format_quantity(value)
    if isinstance(value, Fraction):
        return str(value) if value.denominator == 1 else f"{float(value):g}"
    return str(value)


def show(value) -> str:
    return _show(value)
