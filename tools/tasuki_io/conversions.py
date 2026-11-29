"""Conversion and filter signatures (lib/io/conversions.yaml) and check 10.

A signal pipeline is a list of stages, each `{name: {arg: value, ...}}`.
`check_pipeline` types every stage against its signature, starting from the
channel's output dimension, binds the signature's dimension variables (X, Y,
S) from the input and the arguments, and returns typed stages whose `cpp()`
is a structural C++ aggregate for `tasuki::io::convert::Run<...>`.

`signature_test()` emits the C++ that tests/io_signals compiles to check each
declaration against lib/io/convert.hpp (names, member order, dimensions,
invertibility).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
import re

from .diagnostics import Location, Note, error
from .expr import evaluate
from .types import boolean, known_keys, mapping, scalar, sequence
from .units import Quantity, ROOT, table
from .yaml_strict import Mapping, Node, Scalar, load_file

CONVERSIONS_FILE = ROOT / "lib/io/conversions.yaml"
FORMAT = "tasuki-io-conversions/1"
_VARIABLE = re.compile(r"[A-Z]$")
_FACTOR = re.compile(r"\s*([A-Za-z_]+)\s*")

Dimension = tuple[int, ...]


@dataclass
class ArgSpec:
    name: str
    type: list[tuple[str, int]]        # factors: (quantity name or variable, +1/-1)
    location: Location
    required: bool = False
    default: Node | None = None
    unknown: bool = False
    absolute: bool = False
    minimum: Fraction | None = None
    maximum: Fraction | None = None


@dataclass
class Signature:
    name: str
    kind: str                          # conversion | filter
    cpp: str
    input: list[tuple[str, int]] | None
    output: list[tuple[str, int]] | None
    args: dict[str, ArgSpec]
    location: Location
    inverse: bool = False
    one_unknown: list[str] = field(default_factory=list)


@dataclass
class Stage:
    """One typed pipeline stage, ready for C++ emission."""
    signature: Signature
    input: Dimension
    output: Dimension
    values: dict[str, Fraction | None]  # SI values; None for `unknown`
    location: Location

    def cpp(self) -> str:
        text = self.signature.cpp.replace("$X", dimension_cpp(self.input)) \
            .replace("$Y", dimension_cpp(self.output))
        fields = [f".{name} = {float_cpp(value or Fraction(0))}"
                  for name, value in self.values.items()]
        if self.signature.one_unknown:
            first = self.signature.one_unknown[0]
            fields.append(f".unknown_{first} = {'true' if self.values[first] is None else 'false'}")
        return f"{text}{{{', '.join(fields)}}}"


def dimension_cpp(dimension: Dimension) -> str:
    return "tasuki::io::units::Dimension{" + ", ".join(str(e) for e in dimension) + "}"


def float_cpp(value: Fraction) -> str:
    text = f"{float(value):.9g}"
    if not any(c in text for c in ".en"):
        text += ".0"
    return text + "f"


class Library:
    def __init__(self, path=CONVERSIONS_FILE):
        self.path = path
        root = mapping(load_file(path, str(path.relative_to(ROOT))), "conversions file")
        known_keys(root, ("schema", "conversions", "filters"), "conversions file")
        if "schema" not in root or scalar(root.get("schema")).value != FORMAT:
            raise error(root.location, f"a conversions file starts with 'schema: {FORMAT}'")
        self.conversions = {name.value: self._signature(name, body, "conversion")
                            for name, body in mapping(root.get("conversions")).entries}
        self.filters = {name.value: self._signature(name, body, "filter")
                        for name, body in mapping(root.get("filters")).entries}

    def _signature(self, name: Scalar, node: Node, kind: str) -> Signature:
        body = mapping(node, f"{kind} '{name.value}'")
        keys = ("description", "cpp", "args", "inverse", "one_unknown")
        known_keys(body, keys + (("input", "output") if kind == "conversion" else ()),
                   f"{kind} '{name.value}'")
        if "cpp" not in body:
            raise error(body.location, f"{kind} '{name.value}' needs 'cpp'")
        signature = Signature(name.value, kind, scalar(body.get("cpp")).value,
                              _dimension(body.get("input")) if kind == "conversion" else None,
                              _dimension(body.get("output")) if kind == "conversion" else None,
                              {}, name.location)
        if "inverse" in body:
            signature.inverse = boolean(body.get("inverse"))
        for arg_name, arg_node in mapping(body.get("args") or Mapping(body.location)).entries:
            arg = mapping(arg_node, f"argument '{arg_name.value}'")
            known_keys(arg, ("type", "required", "default", "unknown", "absolute", "min",
                             "max"), f"argument '{arg_name.value}'")
            spec = ArgSpec(arg_name.value, _dimension(arg.get("type")), arg_name.location)
            if "required" in arg:
                spec.required = boolean(arg.get("required"))
            spec.default = arg.get("default")
            if "unknown" in arg:
                spec.unknown = boolean(arg.get("unknown"))
            if "absolute" in arg:
                spec.absolute = boolean(arg.get("absolute"))
            for key in ("min", "max"):
                if key in arg:
                    value = evaluate(scalar(arg.get(key)).value, arg.get(key).location, None)
                    setattr(spec, "minimum" if key == "min" else "maximum", value.value)
            signature.args[spec.name] = spec
        if "one_unknown" in body:
            signature.one_unknown = [scalar(item).value
                                     for item in sequence(body.get("one_unknown")).items]
        return signature

    # ----- check 10 --------------------------------------------------------
    def stage(self, node: Node, input_dim: Dimension, what: str = "conversion") -> Stage:
        """Type one `{name: {args}}` pipeline entry against its signature."""
        library = self.conversions if what == "conversion" else self.filters
        if isinstance(node, Scalar):
            name, args = node, Mapping(node.location)
        else:
            body = mapping(node, what)
            if len(body.entries) != 1:
                raise error(body.location, f"each {what} is one {{name: {{arguments}}}} entry")
            name, args_node = body.entries[0]
            args = mapping(args_node, f"{what} arguments")
        signature = library.get(name.value)
        if signature is None:
            raise error(name.location, f"unknown {what} '{name.value}' (known: "
                        f"{', '.join(sorted(library))})", Note(None, f"see {self.path.name}"))
        bindings: dict[str, Dimension] = {}
        if signature.input is not None:
            _bind(signature.input, input_dim, bindings, name.location,
                  f"'{name.value}' takes {self._show(signature.input, bindings)}, but its input "
                  f"is {table().describe(input_dim)}")
        else:
            bindings["S"] = input_dim
        known_keys(args, tuple(signature.args), f"{what} '{name.value}'")
        values: dict[str, Fraction | None] = {}
        given = {key.value: value for key, value in args.entries}
        # Arguments with a value first, so defaults see every binding.
        for spec in sorted(signature.args.values(), key=lambda s: s.name not in given):
            node_value = given.get(spec.name)
            if node_value is None:
                if spec.required:
                    raise error(args.location, f"'{name.value}' needs argument '{spec.name}'",
                                Note(spec.location, "declared here"))
                if spec.default is None:
                    values[spec.name] = None if spec.unknown else Fraction(0)
                    continue
                node_value = spec.default
            text = scalar(node_value, "argument").value
            if text == "unknown":
                if not spec.unknown:
                    raise error(node_value.location, f"'{spec.name}' cannot be unknown")
                values[spec.name] = None
                continue
            quantity = evaluate(text, node_value.location, None)
            if not spec.absolute:
                quantity = table().as_difference(quantity)
            if node_value is spec.default and quantity.value == 0 and quantity.dimensionless():
                values[spec.name] = Fraction(0)  # a zero default takes any dimension
                continue
            _bind(spec.type, quantity.dimension, bindings, node_value.location,
                  f"'{spec.name}' must be {self._show(spec.type, bindings)}, got "
                  f"{table().describe(quantity.dimension)}")
            if spec.minimum is not None and quantity.value < spec.minimum or \
                    spec.maximum is not None and quantity.value > spec.maximum:
                raise error(node_value.location, f"'{spec.name}' must be from "
                            f"{spec.minimum} to {spec.maximum}")
            values[spec.name] = quantity.value
        # Keep the declared (C++ member) order.
        values = {key: values[key] for key in signature.args}
        if signature.one_unknown:
            unknown = [key for key in signature.one_unknown if values[key] is None]
            if len(unknown) != 1:
                raise error(args.location, f"exactly one of {', '.join(signature.one_unknown)} "
                            f"must be 'unknown' (got {len(unknown)})")
        if signature.output is None:
            output = input_dim
        else:
            output = _evaluate(signature.output, bindings)
            if output is None:
                raise error(name.location, f"cannot tell the output dimension of "
                            f"'{name.value}' from its arguments")
        return Stage(signature, input_dim, output, values, name.location)

    @staticmethod
    def _show(factors, bindings) -> str:
        value = _evaluate(factors, bindings)
        if value is not None:
            return table().describe(value)
        return "*".join(f"{n}" if p > 0 else f"/{n}" for n, p in factors).replace("*/", "/")


def _dimension(node: Node | None) -> list[tuple[str, int]]:
    if node is None:
        raise error(None, "missing dimension")
    text = scalar(node, "dimension").value
    factors: list[tuple[str, int]] = []
    sign = 1
    position = 0
    for part in re.split(r"([*/])", text):
        if part in ("*", "/"):
            sign = 1 if part == "*" else -1
            continue
        name = part.strip()
        if not (_VARIABLE.match(name) or name == "dimensionless"
                or table().quantity(name) is not None):
            raise error(node.location, f"unknown dimension '{name}' in '{text}'")
        factors.append((name, sign))
        position += 1
    return factors


def _value(name: str, bindings: dict[str, Dimension]) -> Dimension | None:
    if _VARIABLE.match(name):
        return bindings.get(name)
    if name == "dimensionless":
        return tuple(0 for _ in table().base)
    return table().quantity(name)


def _evaluate(factors, bindings) -> Dimension | None:
    total = [0] * len(table().base)
    for name, power in factors:
        value = _value(name, bindings)
        if value is None:
            return None
        total = [t + power * v for t, v in zip(total, value)]
    return tuple(total)


def _bind(factors, actual: Dimension, bindings: dict[str, Dimension], location, message):
    """Bind at most one unbound variable so the factors equal `actual`."""
    unbound = [(name, power) for name, power in factors
               if _VARIABLE.match(name) and name not in bindings]
    if len({name for name, _ in unbound}) > 1:
        raise error(location, message + " (too many unknown dimensions)")
    if unbound:
        name, power = unbound[0]
        rest = _evaluate([f for f in factors if f[0] != name], bindings)
        solved = tuple((a - r) * power for a, r in zip(actual, rest))
        bindings[name] = solved
        return
    if _evaluate(factors, bindings) != actual:
        raise error(location, message)


# ----- C++ signature test ----------------------------------------------------
_SAMPLE = {"X": "voltage", "Y": "resistance", "S": "temperature"}


def signature_test(library: Library) -> str:
    """C++ checking each declaration against lib/io/convert.hpp; no bodies run."""
    out = ["// Generated by tools/tasuki_io (conversions). Do not edit.\n",
           "#pragma once\n\n#include \"io/convert.hpp\"\n\n",
           "namespace tasuki::io::convert::signatures {\n\n"]
    sample = {key: table().quantity(value) for key, value in _SAMPLE.items()}
    for name, signature in {**library.conversions, **library.filters}.items():
        input_dim = _evaluate(signature.input, sample) if signature.input else sample["S"]
        output_dim = _evaluate(signature.output, sample) if signature.output else sample["S"]
        values = {arg: None if arg in signature.one_unknown[:1] else Fraction(1)
                  for arg in signature.args}
        stage = Stage(signature, input_dim, output_dim, values, signature.location)
        ident = name
        out.append(f"  // {name}: declared at {signature.location}\n")
        out.append(f"  inline constexpr auto k_{ident} = {stage.cpp()};\n")
        out.append(f"  using T_{ident} = std::remove_cvref_t<decltype(k_{ident})>;\n")
        if signature.kind == "conversion":
            out.append(f"  static_assert(T_{ident}::kIn == {dimension_cpp(input_dim)}, "
                       f"\"{name}: input dimension\");\n")
            out.append(f"  static_assert(T_{ident}::kOut == {dimension_cpp(output_dim)}, "
                       f"\"{name}: output dimension\");\n")
            out.append(f"  static_assert(Invertible<T_{ident}> == "
                       f"{'true' if signature.inverse else 'false'}, \"{name}: inverse\");\n")
        out.append("\n")
    out.append("}  // namespace tasuki::io::convert::signatures\n")
    return "".join(out)


_LIBRARY: Library | None = None


def library() -> Library:
    global _LIBRARY
    if _LIBRARY is None:
        _LIBRARY = Library()
    return _LIBRARY
