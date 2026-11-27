"""Exact unit-bearing quantities for IO descriptions.

Values are `fractions.Fraction` in SI base units, so expressions evaluate
exactly and generated constants are rounded only once, at emission. Units
come from lib/io/units.yaml.

Affine units (degC) are special: `25 degC` is an absolute temperature
(298.15 K) where a property expects one, and a difference (25 K) where a
property expects a difference. An affine quantity therefore cannot take part
in arithmetic; write differences and expressions in K.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from .diagnostics import Location, error
from .yaml_strict import Mapping, Scalar, Sequence, load_file

ROOT = Path(__file__).resolve().parents[2]
UNITS_FILE = ROOT / "lib/io/units.yaml"
LIMIT = Fraction(2) ** 96  # magnitude bound on every intermediate value

Dimension = tuple[int, ...]


@dataclass(frozen=True)
class Unit:
    name: str
    dimension: Dimension
    scale: Fraction            # SI value of one unit
    offset: Fraction = Fraction(0)  # added after scaling (affine units only)

    @property
    def affine(self) -> bool:
        return self.offset != 0


@dataclass(frozen=True)
class Quantity:
    value: Fraction            # in SI base units
    dimension: Dimension
    affine: Unit | None = None  # set only for a lone affine literal

    def dimensionless(self) -> bool:
        return not any(self.dimension)


class UnitTable:
    def __init__(self, path: Path = UNITS_FILE):
        root = load_file(path, _display(path))
        if not isinstance(root, Mapping):
            raise error(root.location, "units file must be a mapping")
        names = _require(root, "dimensions", Sequence)
        self.base = [_scalar(item).value for item in names.items]
        self.units: dict[str, Unit] = {}
        self.quantities: dict[str, Dimension] = {}
        for key, node in _require(root, "quantities", Mapping).entries:
            self.quantities[key.value] = self._dimension(node)
        for key, node in _require(root, "units", Mapping).entries:
            self._add_unit(key, node)

    def _dimension(self, node) -> Dimension:
        if not isinstance(node, Mapping):
            raise error(node.location, "dimension must be a mapping of base: exponent")
        exponents = [0] * len(self.base)
        for key, value in node.entries:
            if key.value not in self.base:
                raise error(key.location, f"unknown base dimension '{key.value}'")
            exponents[self.base.index(key.value)] = _integer(value)
        return tuple(exponents)

    def _add_unit(self, key: Scalar, node) -> None:
        if not isinstance(node, Mapping):
            raise error(node.location, "unit definition must be a mapping")
        scale = _fraction(node.get("scale")) if "scale" in node else Fraction(1)
        offset = _fraction(node.get("offset")) if "offset" in node else Fraction(0)
        if "dimension" in node:
            dimension = self._dimension(node.get("dimension"))
            base_scale, base_offset = Fraction(1), Fraction(0)
        else:
            parent_name = _scalar(_require(node, "of", Scalar)).value
            parent = self.units.get(parent_name)
            if parent is None:
                raise error(node.get("of").location, f"unknown unit '{parent_name}'")
            dimension, base_scale, base_offset = parent.dimension, parent.scale, parent.offset
        unit = Unit(key.value, dimension, scale * base_scale, offset + base_offset)
        names = [key.value]
        if "aliases" in node:
            names += [_scalar(item).value for item in _require(node, "aliases", Sequence).items]
        for name in names:
            if name in self.units:
                raise error(key.location, f"duplicate unit '{name}'")
            self.units[name] = unit

    # ----- queries ---------------------------------------------------------
    def unit(self, name: str) -> Unit | None:
        return self.units.get(name)

    def quantity(self, name: str) -> Dimension | None:
        return self.quantities.get(name)

    def describe(self, dimension: Dimension) -> str:
        for name, value in self.quantities.items():
            if value == dimension:
                return name
        parts = [f"{base}^{power}" if power != 1 else base
                 for base, power in zip(self.base, dimension) if power]
        return "·".join(parts) or "dimensionless"

    @staticmethod
    def as_difference(quantity: Quantity) -> Quantity:
        """Read a lone affine literal as a difference: '5 degC' -> 5 K."""
        if quantity.affine is None:
            return quantity
        return Quantity(quantity.value - quantity.affine.offset, quantity.dimension)

    def convert(self, quantity: Quantity, unit_name: str, location: Location | None,
                difference: bool = False) -> Fraction:
        """The quantity's value expressed in `unit_name`."""
        unit = self.units[unit_name]
        if quantity.dimension != unit.dimension:
            raise error(location, f"expected {self.describe(unit.dimension)}, got "
                        f"{self.describe(quantity.dimension)}")
        value = quantity.value
        if not difference:
            value -= unit.offset
        return value / unit.scale


def format_quantity(quantity: Quantity, units: "UnitTable | None" = None) -> str:
    """Human-readable form using the largest non-affine unit that keeps |value| >= 1.

    Among units of equal scale (Hz and Bd), the first one units.yaml defines wins.
    """
    units = units or table()
    if quantity.affine is not None:
        value = (quantity.value - quantity.affine.offset) / quantity.affine.scale
        return f"{_number(value)} {quantity.affine.name}"
    candidates = sorted({unit.name: unit for unit in units.units.values()
                         if unit.dimension == quantity.dimension and not unit.affine
                         and unit.name.isascii()}.values(), key=lambda unit: unit.scale)
    # Units of equal scale (Hz and Bd) display as the one defined first.
    candidates = list({unit.scale: unit for unit in reversed(candidates)}.values())[::-1]
    if not any(quantity.dimension) and not any(u.scale == 1 for u in candidates):
        return _number(quantity.value)
    if not candidates:
        return f"{_number(quantity.value)} {units.describe(quantity.dimension)} (SI)"
    choice = candidates[0]
    for unit in candidates:
        if unit.scale <= abs(quantity.value) or quantity.value == 0 and unit.scale == 1:
            choice = unit
    if not any(quantity.dimension) and choice.scale != 1:
        return _number(quantity.value)
    return f"{_number(quantity.value / choice.scale)} {choice.name}"


def _number(value: Fraction) -> str:
    if value.denominator == 1:
        return str(value.numerator)
    return f"{float(value):.6g}"


def _display(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def _require(node: Mapping, key: str, kind):
    value = node.get(key)
    if value is None:
        raise error(node.location, f"missing '{key}'")
    if not isinstance(value, kind):
        raise error(value.location, f"'{key}' has the wrong shape")
    return value


def _scalar(node) -> Scalar:
    if not isinstance(node, Scalar):
        raise error(node.location, "expected a scalar")
    return node


def _integer(node) -> int:
    text = _scalar(node).value
    try:
        return int(text, 10)
    except ValueError:
        raise error(node.location, f"expected an integer, got '{text}'") from None


def _fraction(node) -> Fraction:
    text = _scalar(node).value
    try:
        return Fraction(text)
    except (ValueError, ZeroDivisionError):
        raise error(node.location, f"expected an exact number, got '{text}'") from None


_TABLE: UnitTable | None = None


def table() -> UnitTable:
    global _TABLE
    if _TABLE is None:
        _TABLE = UnitTable()
    return _TABLE


def bounded(value: Fraction, location: Location | None) -> Fraction:
    if abs(value) > LIMIT or value.denominator > LIMIT:
        raise error(location, "value out of range (exact arithmetic limit is 2^96)")
    return value
