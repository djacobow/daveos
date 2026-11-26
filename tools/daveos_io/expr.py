"""Pure, exact expressions over unit-bearing quantities.

Grammar (whitespace between tokens is free):

    expression := term (('+' | '-') term)*
    term       := unary (('*' | '/') unary)*
    unary      := ('-' | '+') unary | power
    power      := atom ('^' unary)?            # exponent: dimensionless integer
    atom       := number unit? | '(' expression ')' | '$' name
                | function '(' expression (',' expression)* ')'
    number     := 123 | 1_000 | 3.1448 | 1e3 | .5 | 0x68 | 0b1010
    function   := min | max | clamp | abs

Every value is a `units.Quantity` with an exact Fraction value. Nothing is
executed: there are no variables other than `$name` references supplied by
the caller, and no side effects.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import re
from typing import Callable

from .diagnostics import Location, error
from .units import Quantity, UnitTable, bounded, table

_NUMBER = re.compile(
    r"0[xX](?P<hex>[0-9a-fA-F](?:_?[0-9a-fA-F])*)"
    r"|0[bB](?P<bin>[01](?:_?[01])*)"
    r"|(?P<dec>(?:\d(?:_?\d)*)?(?:\.\d(?:_?\d)*)?)(?P<exp>[eE][+-]?\d+)?")
_IDENT = re.compile(r"[A-Za-zµΩ°_][A-Za-z0-9_µΩ°]*")
FUNCTIONS = {"min": (2, None), "max": (2, None), "clamp": (3, 3), "abs": (1, 1)}
MAX_EXPONENT = 64

Resolver = Callable[[str, Location], Quantity]


@dataclass(frozen=True)
class _Token:
    kind: str    # number, ident, ref, op, end
    text: str
    offset: int
    value: Fraction | None = None


class _Lexer:
    def __init__(self, text: str, base: Location | None):
        self.text = text
        self.base = base
        self.tokens = self._scan()

    def at(self, offset: int) -> Location | None:
        if self.base is None:
            return None
        return Location(self.base.file, self.base.line, self.base.column + offset)

    def _scan(self) -> list[_Token]:
        tokens: list[_Token] = []
        index = 0
        text = self.text
        while index < len(text):
            char = text[index]
            if char == " ":
                index += 1
                continue
            if char.isdigit() or (char == "." and index + 1 < len(text)
                                  and text[index + 1].isdigit()):
                if text[index:index + 2].lower() in ("0x", "0b") and not (
                        index + 2 < len(text) and text[index + 2].isalnum()):
                    raise error(self.at(index), "malformed number")
                match = _NUMBER.match(text, index)
                if not match or match.end() == index:
                    raise error(self.at(index), "malformed number")
                end = match.end()
                if end < len(text) and (text[end].isalnum() or text[end] in "_.") and \
                        not text[end].isalpha():
                    raise error(self.at(index), f"malformed number '{text[index:end + 1]}'")
                if match.group("hex") is not None:
                    value = Fraction(int(match.group("hex").replace("_", ""), 16))
                elif match.group("bin") is not None:
                    value = Fraction(int(match.group("bin").replace("_", ""), 2))
                else:
                    digits = match.group(0).replace("_", "")
                    value = Fraction(digits)
                tokens.append(_Token("number", text[index:end], index, value))
                index = end
                continue
            if char == "$":
                match = _IDENT.match(text, index + 1)
                if not match:
                    raise error(self.at(index), "expected a name after '$'")
                tokens.append(_Token("ref", match.group(0), index))
                index = match.end()
                continue
            match = _IDENT.match(text, index)
            if match:
                tokens.append(_Token("ident", match.group(0), index))
                index = match.end()
                continue
            if char in "+-*/^(),":
                tokens.append(_Token("op", char, index))
                index += 1
                continue
            raise error(self.at(index), f"unexpected character '{char}' in expression")
        tokens.append(_Token("end", "", len(text)))
        return tokens


class _Parser:
    def __init__(self, text: str, base: Location | None, resolve: Resolver | None,
                 units: UnitTable):
        self.lexer = _Lexer(text, base)
        self.tokens = self.lexer.tokens
        self.index = 0
        self.resolve = resolve
        self.units = units

    def peek(self) -> _Token:
        return self.tokens[self.index]

    def take(self) -> _Token:
        token = self.tokens[self.index]
        self.index += 1
        return token

    def at(self, token: _Token) -> Location | None:
        return self.lexer.at(token.offset)

    def expect(self, text: str) -> _Token:
        token = self.take()
        if token.text != text or token.kind != "op":
            found = token.text or "end of expression"
            raise error(self.at(token), f"expected '{text}', found '{found}'")
        return token

    def parse(self) -> Quantity:
        if self.peek().kind == "end":
            raise error(self.at(self.peek()), "empty expression")
        value = self.expression()
        token = self.peek()
        if token.kind != "end":
            raise error(self.at(token), f"unexpected '{token.text}' in expression")
        return value

    # ----- grammar ---------------------------------------------------------
    def expression(self) -> Quantity:
        left = self.term()
        while self.peek().kind == "op" and self.peek().text in "+-":
            op = self.take()
            right = self.term()
            self.no_affine(op, left, right)
            if left.dimension != right.dimension:
                raise error(self.at(op), f"cannot {'add' if op.text == '+' else 'subtract'} "
                            f"{self.units.describe(right.dimension)} "
                            f"{'to' if op.text == '+' else 'from'} "
                            f"{self.units.describe(left.dimension)}")
            value = left.value + right.value if op.text == "+" else left.value - right.value
            left = Quantity(bounded(value, self.at(op)), left.dimension)
        return left

    def term(self) -> Quantity:
        left = self.unary()
        while self.peek().kind == "op" and self.peek().text in "*/":
            op = self.take()
            right = self.unary()
            self.no_affine(op, left, right)
            if op.text == "*":
                value = left.value * right.value
                dimension = tuple(a + b for a, b in zip(left.dimension, right.dimension))
            else:
                if right.value == 0:
                    raise error(self.at(op), "division by zero")
                value = left.value / right.value
                dimension = tuple(a - b for a, b in zip(left.dimension, right.dimension))
            left = Quantity(bounded(value, self.at(op)), dimension)
        return left

    def unary(self) -> Quantity:
        token = self.peek()
        if token.kind == "op" and token.text in "+-":
            self.take()
            following = self.peek()
            if following.kind == "number" and not self._exponent_follows():
                # A signed literal: '-40 degC' is one value, not arithmetic.
                return self.atom(negate=token.text == "-")
            operand = self.unary()
            self.no_affine(token, operand)
            value = -operand.value if token.text == "-" else operand.value
            return Quantity(value, operand.dimension)
        return self.power()

    def power(self) -> Quantity:
        base = self.atom()
        if self.peek().kind == "op" and self.peek().text == "^":
            op = self.take()
            exponent = self.unary()
            self.no_affine(op, base, exponent)
            if not exponent.dimensionless() or exponent.value.denominator != 1:
                raise error(self.at(op), "exponent must be a dimensionless integer")
            power = int(exponent.value)
            if abs(power) > MAX_EXPONENT:
                raise error(self.at(op), f"exponent beyond ±{MAX_EXPONENT}")
            if base.value == 0 and power < 0:
                raise error(self.at(op), "division by zero")
            value = bounded(base.value ** power, self.at(op))
            return Quantity(value, tuple(d * power for d in base.dimension))
        return base

    def _exponent_follows(self) -> bool:
        """True when the number after a sign is raised to a power (-2^2 = -(2^2))."""
        after = self.index + 1
        if self.tokens[after].kind == "ident" and self.tokens[after].text not in FUNCTIONS:
            after += 1
        return self.tokens[after].kind == "op" and self.tokens[after].text == "^"

    def atom(self, negate: bool = False) -> Quantity:
        token = self.take()
        if token.kind == "number":
            if negate:
                token = _Token(token.kind, "-" + token.text, token.offset, -token.value)
            unit_token = self.peek()
            if unit_token.kind == "ident" and unit_token.text not in FUNCTIONS:
                self.take()
                unit = self.units.unit(unit_token.text)
                if unit is None:
                    raise error(self.at(unit_token), f"unknown unit '{unit_token.text}'")
                value = bounded(token.value * unit.scale + unit.offset, self.at(token))
                return Quantity(value, unit.dimension, unit if unit.affine else None)
            return Quantity(bounded(token.value, self.at(token)), self.dimensionless())
        if token.kind == "op" and token.text == "(":
            value = self.expression()
            self.expect(")")
            if self.peek().kind == "ident" and self.peek().text not in FUNCTIONS:
                raise error(self.at(self.peek()), "a unit must follow a number; write "
                            "'(…) * 1 V' to give an expression a unit")
            return value
        if token.kind == "ref":
            if self.resolve is None:
                raise error(self.at(token), f"'${token.text}' cannot be used here")
            return self.resolve(token.text, self.at(token))
        if token.kind == "ident":
            if token.text in FUNCTIONS:
                return self.call(token)
            if self.units.unit(token.text):
                raise error(self.at(token), f"unit '{token.text}' needs a number before it")
            raise error(self.at(token), f"unknown name '{token.text}' (use '$name' for "
                        "references)")
        found = token.text or "end of expression"
        raise error(self.at(token), f"expected a value, found '{found}'")

    def call(self, name: _Token) -> Quantity:
        self.expect("(")
        args = [self.expression()]
        while self.peek().kind == "op" and self.peek().text == ",":
            self.take()
            args.append(self.expression())
        self.expect(")")
        low, high = FUNCTIONS[name.text]
        if len(args) < low or (high is not None and len(args) > high):
            count = f"{low}" if low == high else f"at least {low}"
            raise error(self.at(name), f"{name.text}() takes {count} arguments")
        self.no_affine(name, *args)
        for arg in args[1:]:
            if arg.dimension != args[0].dimension:
                raise error(self.at(name), f"{name.text}() arguments must have the same "
                            "dimension")
        values = [arg.value for arg in args]
        if name.text == "min":
            value = min(values)
        elif name.text == "max":
            value = max(values)
        elif name.text == "abs":
            value = abs(values[0])
        else:
            if values[1] > values[2]:
                raise error(self.at(name), "clamp() lower bound exceeds upper bound")
            value = min(max(values[0], values[1]), values[2])
        return Quantity(value, args[0].dimension)

    # ----- helpers ---------------------------------------------------------
    def dimensionless(self):
        return tuple(0 for _ in self.units.base)

    def no_affine(self, token: _Token, *operands: Quantity) -> None:
        for operand in operands:
            if operand.affine is not None:
                raise error(self.at(token), f"'{operand.affine.name}' is an affine unit and "
                            "cannot be used in arithmetic; use K")


def evaluate(text: str, location: Location | None = None, resolve: Resolver | None = None,
             units: UnitTable | None = None) -> Quantity:
    """Evaluate one expression. `location` is where `text` starts."""
    return _Parser(text, location, resolve, units or table()).parse()
