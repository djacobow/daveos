"""`when:` presence predicates.

    predicate  := or
    or         := and ('or' and)*
    and        := not ('and' not)*
    not        := 'not' not | '(' predicate ')' | 'true' | 'false' | test
    test       := variable ('==' | '!=' | '<' | '<=' | '>' | '>=') symbol
                | variable 'has' symbol

Variables are declared in a description's `variables:` block with a kind
(`build` or `runtime`) and an ordered list of `values`; ordering comparisons
use that order. Two build variables are built in: `board` (a symbol) and
`features` (a list, tested with `has`). Values of declared variables are
checked against their declared values, so a typo is an error rather than a
silently false predicate.

`partial()` substitutes build variables and simplifies. The result is True,
False, or a residual predicate over runtime variables, which presence checks
(check 9) evaluate per variant.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .diagnostics import Location, error

BUILTINS = ("board", "features")
_TOKEN = re.compile(r"\s*(==|!=|<=|>=|<|>|\(|\)|[A-Za-z0-9_][A-Za-z0-9_.-]*)")


@dataclass(frozen=True)
class Variable:
    name: str
    kind: str                       # build | runtime
    values: tuple[str, ...] | None  # ordered; None means unconstrained symbol
    is_list: bool = False
    location: Location | None = None


BUILTIN_VARIABLES = {
    "board": Variable("board", "build", None),
    "features": Variable("features", "build", None, is_list=True),
}


# ----- AST -------------------------------------------------------------------
@dataclass(frozen=True)
class Test:
    variable: str
    op: str
    value: str

    def __str__(self) -> str:
        return f"{self.variable} {self.op} {self.value}"


@dataclass(frozen=True)
class Not:
    operand: object

    def __str__(self) -> str:
        return f"not {_wrap(self.operand)}"


@dataclass(frozen=True)
class And:
    operands: tuple

    def __str__(self) -> str:
        return " and ".join(_wrap(item) for item in self.operands)


@dataclass(frozen=True)
class Or:
    operands: tuple

    def __str__(self) -> str:
        return " or ".join(_wrap(item) for item in self.operands)


def _wrap(node) -> str:
    return f"({node})" if isinstance(node, (And, Or)) else str(node)


Predicate = object  # True | False | Test | Not | And | Or


# ----- parsing ---------------------------------------------------------------
def parse(text: str, location: Location | None, variables: dict[str, Variable]) -> Predicate:
    tokens: list[tuple[str, int]] = []
    index = 0
    while index < len(text):
        if text[index] == " ":
            index += 1
            continue
        match = _TOKEN.match(text, index)
        if not match or match.end(1) == index:
            raise error(_at(location, index), f"unexpected character '{text[index]}' in "
                        "predicate")
        tokens.append((match.group(1), match.start(1)))
        index = match.end()
    parser = _Parser(tokens, location, variables, len(text))
    result = parser.disjunction()
    if parser.index < len(tokens):
        token, offset = tokens[parser.index]
        raise error(_at(location, offset), f"unexpected '{token}' in predicate")
    return result


def _at(location: Location | None, offset: int) -> Location | None:
    if location is None:
        return None
    return Location(location.file, location.line, location.column + offset)


class _Parser:
    OPERATORS = ("==", "!=", "<", "<=", ">", ">=", "has")

    def __init__(self, tokens, location, variables, length):
        self.tokens = tokens
        self.index = 0
        self.location = location
        self.variables = variables
        self.length = length

    def peek(self) -> str | None:
        return self.tokens[self.index][0] if self.index < len(self.tokens) else None

    def offset(self) -> int:
        return self.tokens[self.index][1] if self.index < len(self.tokens) else self.length

    def take(self) -> tuple[str, int]:
        if self.index >= len(self.tokens):
            raise error(_at(self.location, self.length), "predicate ends too early")
        token = self.tokens[self.index]
        self.index += 1
        return token

    def disjunction(self):
        items = [self.conjunction()]
        while self.peek() == "or":
            self.take()
            items.append(self.conjunction())
        return items[0] if len(items) == 1 else Or(tuple(items))

    def conjunction(self):
        items = [self.negation()]
        while self.peek() == "and":
            self.take()
            items.append(self.negation())
        return items[0] if len(items) == 1 else And(tuple(items))

    def negation(self):
        token = self.peek()
        if token == "not":
            self.take()
            return Not(self.negation())
        if token == "(":
            self.take()
            inner = self.disjunction()
            if self.peek() != ")":
                raise error(_at(self.location, self.offset()), "expected ')'")
            self.take()
            return inner
        if token in ("true", "false"):
            self.take()
            return token == "true"
        return self.test()

    def test(self) -> Test:
        name, offset = self.take()
        variable = self.variables.get(name)
        if variable is None:
            raise error(_at(self.location, offset), f"unknown variable '{name}' (declare it "
                        "under 'variables:')")
        op, op_offset = self.take()
        if op not in self.OPERATORS:
            raise error(_at(self.location, op_offset), f"expected a comparison after '{name}', "
                        f"found '{op}'")
        value, value_offset = self.take()
        if value in ("and", "or", "not", "(", ")") or value in self.OPERATORS:
            raise error(_at(self.location, value_offset), f"expected a value, found '{value}'")
        if variable.is_list != (op == "has"):
            raise error(_at(self.location, op_offset), f"use 'has' with list variable '{name}'"
                        if variable.is_list else f"'has' applies to list variables, not '{name}'")
        if op in ("<", "<=", ">", ">=") and variable.values is None:
            raise error(_at(self.location, op_offset), f"'{name}' has no declared order")
        if variable.values is not None and value not in variable.values:
            raise error(_at(self.location, value_offset), f"'{value}' is not a value of "
                        f"'{name}' ({', '.join(variable.values)})")
        return Test(name, op, value)


# ----- evaluation ------------------------------------------------------------
def partial(predicate: Predicate, assignment: dict[str, object],
            variables: dict[str, Variable]) -> Predicate:
    """Substitute assigned variables and simplify."""
    if isinstance(predicate, bool):
        return predicate
    if isinstance(predicate, Test):
        if predicate.variable not in assignment:
            return predicate
        return _compare(predicate, assignment[predicate.variable], variables[predicate.variable])
    if isinstance(predicate, Not):
        inner = partial(predicate.operand, assignment, variables)
        return (not inner) if isinstance(inner, bool) else Not(inner)
    is_and = isinstance(predicate, And)
    kept = []
    for item in predicate.operands:
        value = partial(item, assignment, variables)
        if isinstance(value, bool):
            if value != is_and:      # False in an and, True in an or
                return value
            continue
        kept.append(value)
    if not kept:
        return is_and
    if len(kept) == 1:
        return kept[0]
    return And(tuple(kept)) if is_and else Or(tuple(kept))


def _compare(test: Test, actual, variable: Variable) -> bool:
    if test.op == "has":
        return test.value in actual
    if test.op == "==":
        return actual == test.value
    if test.op == "!=":
        return actual != test.value
    order = variable.values
    left, right = order.index(actual), order.index(test.value)
    return {"<": left < right, "<=": left <= right, ">": left > right,
            ">=": left >= right}[test.op]


def variables_in(predicate: Predicate) -> set[str]:
    if isinstance(predicate, bool):
        return set()
    if isinstance(predicate, Test):
        return {predicate.variable}
    if isinstance(predicate, Not):
        return variables_in(predicate.operand)
    result: set[str] = set()
    for item in predicate.operands:
        result |= variables_in(item)
    return result


def conjoin(left: Predicate, right: Predicate) -> Predicate:
    if left is True:
        return right
    if right is True:
        return left
    if left is False or right is False:
        return False
    return And((left, right))
