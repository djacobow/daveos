"""Strict YAML subset parser with source locations (plan decision P1).

Accepted, and parsed exactly as YAML 1.2 would:
  * one document; block mappings and block sequences (including a sequence
    at the same indentation as its parent key, and compact mappings inside
    sequence items);
  * flow mappings and sequences, which may span lines between tokens;
  * plain, single-quoted and double-quoted scalars;
  * comments.

Every scalar is returned as a string; types come from bindings, never from
YAML's implicit typing. Everything else is rejected with a located error:
anchors, aliases, tags, merge keys, block scalars, complex keys, document
markers, directives, tabs in indentation, duplicate keys, empty values, and
plain scalars that real YAML would parse differently (for example a
`: ` inside a value, or a flow scalar containing brackets or a parenthesised
comma). The goal is a subset: any accepted document means the same thing to
an ordinary YAML parser.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .diagnostics import Location, Note, error

MAX_DEPTH = 64
_RESERVED_START = {"@": "reserved indicator '@'", "`": "reserved indicator '`'",
                   "%": "directives", "&": "anchors", "*": "aliases", "!": "tags",
                   "|": "block scalars", ">": "block scalars", "?": "complex keys"}
_DOUBLE_ESCAPES = {"\\": "\\", '"': '"', "/": "/", "n": "\n", "t": "\t", "r": "\r",
                   "0": "\0", "b": "\b", "f": "\f", " ": " "}


@dataclass(eq=False)
class Node:
    location: Location


@dataclass(eq=False)
class Scalar(Node):
    value: str
    quoted: bool = False

    def __repr__(self) -> str:
        return f"Scalar({self.value!r})"


@dataclass(eq=False)
class Sequence(Node):
    items: list[Node] = field(default_factory=list)


@dataclass(eq=False)
class Mapping(Node):
    """Ordered mapping; keys are unique scalar strings."""
    entries: list[tuple[Scalar, Node]] = field(default_factory=list)

    def get(self, key: str) -> Node | None:
        for name, value in self.entries:
            if name.value == key:
                return value
        return None

    def key(self, key: str) -> Scalar | None:
        for name, _ in self.entries:
            if name.value == key:
                return name
        return None

    def keys(self) -> list[str]:
        return [name.value for name, _ in self.entries]

    def __contains__(self, key: str) -> bool:
        return self.key(key) is not None


def _no_tabs(parser, raw: str, start: int) -> None:
    if "\t" in raw:
        parser.fail("tab character outside quotes; use spaces or quote the value",
                    start + raw.index("\t"))


def to_python(node: Node):
    """Plain dict/list/str view, for tests and debugging."""
    if isinstance(node, Scalar):
        return node.value
    if isinstance(node, Sequence):
        return [to_python(item) for item in node.items]
    assert isinstance(node, Mapping)
    return {key.value: to_python(value) for key, value in node.entries}


def load_file(path: Path | str, display: str | None = None) -> Node:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as problem:
        raise error(None, f"cannot read {display or path}: {problem}") from None
    return loads(text, display or str(path))


def loads(text: str, filename: str = "<string>") -> Node:
    return _Parser(text, filename).document()


class _Parser:
    def __init__(self, text: str, filename: str):
        if text.startswith("﻿"):
            text = text[1:]
        self.text = text.replace("\r\n", "\n")
        self.file = filename
        self.pos = 0
        self.depth = 0
        # Offsets of line starts, for offset -> (line, column).
        self.starts = [0] + [i + 1 for i, c in enumerate(self.text) if c == "\n"]

    # ----- positions -------------------------------------------------------
    def loc(self, offset: int | None = None) -> Location:
        offset = self.pos if offset is None else offset
        lo, hi = 0, len(self.starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.starts[mid] <= offset:
                lo = mid
            else:
                hi = mid - 1
        return Location(self.file, lo + 1, offset - self.starts[lo] + 1)

    def fail(self, message: str, offset: int | None = None, *notes: Note):
        raise error(self.loc(offset), message, *notes)

    def peek(self, offset: int = 0) -> str:
        index = self.pos + offset
        return self.text[index] if index < len(self.text) else ""

    def line_end(self, offset: int | None = None) -> int:
        offset = self.pos if offset is None else offset
        end = self.text.find("\n", offset)
        return len(self.text) if end < 0 else end

    def column(self, offset: int | None = None) -> int:
        """0-based column of an offset."""
        return self.loc(offset).column - 1

    # ----- lines -----------------------------------------------------------
    def next_content_line(self) -> tuple[int, int] | None:
        """Skip blank and comment-only lines from the start of a line.

        Returns (offset of first content character, indent) without moving,
        or None at end of input. Rejects tabs in indentation.
        """
        offset = self.pos
        while offset < len(self.text):
            line_start = offset
            while offset < len(self.text) and self.text[offset] == " ":
                offset += 1
            if offset < len(self.text) and self.text[offset] == "\t":
                self.fail("tab in indentation; use spaces", offset)
            if offset >= len(self.text):
                return None
            char = self.text[offset]
            if char == "\n":
                offset += 1
                continue
            if char == "#":
                offset = self.line_end(offset) + 1
                continue
            return offset, offset - line_start
        return None

    def finish_line(self) -> None:
        """Allow only spaces and a comment before the end of the line."""
        while self.peek() == " ":
            self.pos += 1
        if self.peek() == "\t":
            self.fail("tab character outside quotes; use spaces")
        if self.peek() == "#":
            self.pos = self.line_end()
        if self.peek() not in ("", "\n"):
            self.fail(f"unexpected {self.peek()!r} after value")
        if self.peek() == "\n":
            self.pos += 1

    # ----- document --------------------------------------------------------
    def document(self) -> Node:
        found = self.next_content_line()
        if found is None:
            self.fail("empty document", 0)
        offset, indent = found
        for marker in ("---", "..."):
            if self.text.startswith(marker, offset):
                self.fail("document markers are not supported; one document per file", offset)
        if self.text[offset] == "%":
            self.fail("directives are not supported", offset)
        if indent != 0:
            self.fail("document must start at column 1", offset)
        self.pos = offset
        node = self.block(0)
        rest = self.next_content_line()
        if rest is not None:
            self.fail("unexpected content; check indentation", rest[0])
        return node

    def enter(self) -> None:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            self.fail(f"nesting deeper than {MAX_DEPTH} levels")

    def check_plain_start(self, offset: int) -> None:
        """YAML forbids these characters at the start of a plain scalar."""
        char = self.text[offset] if offset < len(self.text) else ""
        if char in _RESERVED_START:
            self.fail(f"{_RESERVED_START[char]} are not supported" if char not in "@`"
                      else f"{_RESERVED_START[char]} cannot start a value", offset)
        if char in ",[]{}#:":
            self.fail(f"'{char}' cannot start a plain value; quote it", offset)

    # ----- block context ---------------------------------------------------
    def is_sequence_entry(self, offset: int) -> bool:
        return self.text.startswith("-", offset) and (
            offset + 1 >= len(self.text) or self.text[offset + 1] in " \n")

    def block(self, indent: int) -> Node:
        """Parse a block node whose first line starts at self.pos (column indent)."""
        self.enter()
        try:
            if self.is_sequence_entry(self.pos):
                return self.block_sequence(indent)
            return self.block_mapping(indent)
        finally:
            self.depth -= 1

    def block_sequence(self, indent: int) -> Sequence:
        node = Sequence(self.loc())
        while True:
            item_start = self.pos
            self.pos += 1  # '-'
            while self.peek() == " ":
                self.pos += 1
            if self.peek() in ("", "\n", "#"):
                self.finish_line()
                found = self.next_content_line()
                if found is None or found[1] <= indent:
                    self.fail("empty sequence item; write [] or {} explicitly", item_start)
                self.pos = found[0]
                node.items.append(self.block(found[1]))
            elif self.is_sequence_entry(self.pos):
                node.items.append(self.block(self.column()))
            elif self.peek() in "[{":
                node.items.append(self.inline_value())  # a flow collection, not a key
            elif self.looks_like_key(self.pos):
                node.items.append(self.block(self.column()))
            else:
                node.items.append(self.inline_value())
            found = self.next_content_line()
            if found is None or found[1] < indent:
                return node
            if found[1] > indent:
                self.fail("unexpected indentation in sequence", found[0])
            if not self.is_sequence_entry(found[0]):
                return node  # a sibling mapping key at the parent's indent
            self.pos = found[0]

    def block_mapping(self, indent: int) -> Mapping:
        node = Mapping(self.loc())
        seen: dict[str, Scalar] = {}
        while True:
            key = self.block_key()
            if key.value in seen:
                raise error(key.location, f"duplicate key '{key.value}'",
                            Note(seen[key.value].location, "first defined here"))
            seen[key.value] = key
            while self.peek() == " ":
                self.pos += 1
            if self.peek() in ("", "\n", "#"):
                self.finish_line()
                found = self.next_content_line()
                if found is not None and found[1] > indent:
                    self.pos = found[0]
                    value = self.block(found[1])
                elif (found is not None and found[1] == indent
                      and self.is_sequence_entry(found[0])):
                    self.pos = found[0]
                    self.enter()
                    try:
                        value = self.block_sequence(indent)
                    finally:
                        self.depth -= 1
                else:
                    raise error(key.location, f"key '{key.value}' has no value; "
                                "write [] or {} for an empty collection")
            else:
                value = self.inline_value()
            node.entries.append((key, value))
            found = self.next_content_line()
            if found is None or found[1] < indent:
                return node
            if found[1] > indent:
                self.fail("unexpected indentation; check the previous value", found[0])
            if self.is_sequence_entry(found[0]):
                self.fail("sequence item where a mapping key was expected", found[0])
            self.pos = found[0]

    def looks_like_key(self, offset: int) -> bool:
        """True when the rest of this line starts with `key:` (block key)."""
        end = self.line_end(offset)
        char = self.text[offset] if offset < end else ""
        if char in ('"', "'"):
            closing = self._quoted_end(offset)
            return closing is not None and self._is_separator(closing)
        index = offset
        while index < end:
            if self.text[index] == "#" and index > offset and self.text[index - 1] == " ":
                return False
            if self.text[index] == ":" and self._is_separator(index):
                return True
            index += 1
        return False

    def _is_separator(self, offset: int) -> bool:
        return (offset < len(self.text) and self.text[offset] == ":"
                and (offset + 1 >= len(self.text) or self.text[offset + 1] in " \n"))

    def _quoted_end(self, offset: int) -> int | None:
        quote = self.text[offset]
        index = offset + 1
        end = self.line_end(offset)
        while index < end:
            char = self.text[index]
            if quote == "'" and char == "'":
                if index + 1 < end and self.text[index + 1] == "'":
                    index += 2
                    continue
                return index + 1
            if quote == '"' and char == "\\":
                index += 2
                continue
            if quote == '"' and char == '"':
                return index + 1
            index += 1
        return None

    def block_key(self) -> Scalar:
        start = self.pos
        char = self.peek()
        if char not in ('"', "'"):
            if char in "[{":
                self.fail("flow collections cannot be keys")
            self.check_plain_start(start)
        if char in ('"', "'"):
            key = self.quoted()
        else:
            end = self.line_end()
            index = start
            while index < end and not self._is_separator(index):
                if self.text[index] == "#" and index > start and self.text[index - 1] == " ":
                    break
                index += 1
            if index >= end or not self._is_separator(index):
                self.fail("expected 'key: value'")
            raw = self.text[start:index].rstrip(" ")
            if not raw:
                self.fail("empty key")
            _no_tabs(self, raw, start)
            key = Scalar(self.loc(start), raw)
            self.pos = index
        if key.value == "<<" and not key.quoted:
            raise error(key.location, "merge keys ('<<') are not supported")
        while self.peek() == " ":
            self.pos += 1
        if not self._is_separator(self.pos):
            self.fail("expected ':' after key")
        self.pos += 1
        return key

    def inline_value(self) -> Node:
        """A value on the current line in block context."""
        char = self.peek()
        if char in "[{":
            node = self.flow_node()
            self.finish_line()
            return node
        if char in ('"', "'"):
            node = self.quoted()
            self.finish_line()
            return node
        if self.is_sequence_entry(self.pos):
            self.fail("a sequence cannot start on the same line as its key; "
                      "move it to the next line")
        self.check_plain_start(self.pos)
        start = self.pos
        end = self.line_end()
        index = start
        while index < end:
            if self.text[index] == "#" and self.text[index - 1] == " ":
                break
            if self._is_separator(index):
                self.fail("': ' inside a plain value; quote the value", index)
            index += 1
        raw = self.text[start:index].rstrip(" ")
        _no_tabs(self, raw, start)
        self.pos = index
        self.finish_line()
        return Scalar(self.loc(start), raw)

    # ----- scalars ---------------------------------------------------------
    def quoted(self) -> Scalar:
        start = self.pos
        quote = self.peek()
        self.pos += 1
        parts: list[str] = []
        while True:
            char = self.peek()
            if char in ("", "\n"):
                self.fail("unterminated quoted scalar (quoted scalars must fit on one line)",
                          start)
            if quote == "'":
                if char == "'":
                    if self.peek(1) == "'":
                        parts.append("'")
                        self.pos += 2
                        continue
                    self.pos += 1
                    break
                parts.append(char)
                self.pos += 1
                continue
            if char == '"':
                self.pos += 1
                break
            if char == "\\":
                code = self.peek(1)
                if code in _DOUBLE_ESCAPES:
                    parts.append(_DOUBLE_ESCAPES[code])
                    self.pos += 2
                    continue
                if code in ("x", "u", "U"):
                    width = {"x": 2, "u": 4, "U": 8}[code]
                    digits = self.text[self.pos + 2:self.pos + 2 + width]
                    try:
                        if len(digits) != width or any(
                                c not in "0123456789abcdefABCDEF" for c in digits):
                            raise ValueError
                        parts.append(chr(int(digits, 16)))
                    except ValueError:
                        self.fail(f"invalid \\{code} escape")
                    self.pos += 2 + width
                    continue
                self.fail(f"unsupported escape '\\{code}'")
            parts.append(char)
            self.pos += 1
        return Scalar(self.loc(start), "".join(parts), quoted=True)

    # ----- flow context ----------------------------------------------------
    def skip_flow_space(self) -> None:
        while True:
            char = self.peek()
            if char in (" ", "\n"):
                self.pos += 1
            elif char == "\t":
                self.fail("tab in flow collection; use spaces")
            elif char == "#" and (self.pos == 0 or self.text[self.pos - 1] in " \n"):
                self.pos = self.line_end()
            else:
                return

    def flow_node(self, in_sequence: bool = False) -> Node:
        self.enter()
        try:
            char = self.peek()
            if char == "{":
                return self.flow_mapping()
            if char == "[":
                return self.flow_sequence()
            if char in ('"', "'"):
                return self.quoted()
            return self.flow_plain(stop_at_colon=in_sequence)
        finally:
            self.depth -= 1

    def flow_mapping(self) -> Mapping:
        node = Mapping(self.loc())
        open_at = self.pos
        self.pos += 1
        seen: dict[str, Scalar] = {}
        after_comma = False
        while True:
            self.skip_flow_space()
            if self.peek() == "}":
                if after_comma:
                    self.fail("trailing comma in flow mapping")
                self.pos += 1
                return node
            if self.peek() == "":
                self.fail("unterminated flow mapping", open_at)
            if self.peek() in ('"', "'"):
                key = self.quoted()
            else:
                if self.peek() in "[{,":
                    self.fail("expected a key in flow mapping")
                key = self.flow_plain(stop_at_colon=True)
            if key.value == "<<" and not key.quoted:
                raise error(key.location, "merge keys ('<<') are not supported")
            if key.value in seen:
                raise error(key.location, f"duplicate key '{key.value}'",
                            Note(seen[key.value].location, "first defined here"))
            seen[key.value] = key
            while self.peek() == " ":  # an implicit key's ':' is on the same line
                self.pos += 1
            if self.peek() != ":":
                notes = ()
                if after_comma and node.entries:
                    previous_key, previous = node.entries[-1]
                    notes = (Note(previous.location,
                                  f"the ',' ended the value of '{previous_key.value}'; "
                                  "quote values that contain commas"),)
                raise error(key.location, f"expected ':' after key '{key.value}' "
                            "(flow mappings need explicit values)", *notes)
            self.pos += 1
            if self.peek() not in (" ", "\n") and not key.quoted:
                self.fail("expected a space after ':'")
            self.skip_flow_space()
            if self.peek() in (",", "}"):
                self.fail(f"key '{key.value}' has no value")
            value = self.flow_node()
            node.entries.append((key, value))
            self.skip_flow_space()
            after_comma = self.peek() == ","
            if after_comma:
                self.pos += 1
                continue
            if self.peek() == "":
                self.fail("unterminated flow mapping", open_at)
            if self.peek() != "}":
                self.fail("expected ',' or '}' in flow mapping")

    def flow_sequence(self) -> Sequence:
        node = Sequence(self.loc())
        open_at = self.pos
        self.pos += 1
        after_comma = False
        while True:
            self.skip_flow_space()
            if self.peek() == "]":
                if after_comma:
                    self.fail("trailing comma in flow sequence")
                self.pos += 1
                return node
            if self.peek() == "":
                self.fail("unterminated flow sequence", open_at)
            if self.peek() == ",":
                self.fail("empty flow sequence item")
            node.items.append(self.flow_node(in_sequence=True))
            self.skip_flow_space()
            if self.peek() == ":":
                self.fail("single-pair mappings inside flow sequences are not supported; "
                          "use {key: value}")
            after_comma = self.peek() == ","
            if after_comma:
                self.pos += 1
                continue
            if self.peek() == "":
                self.fail("unterminated flow sequence", open_at)
            if self.peek() != "]":
                self.fail("expected ',' or ']' in flow sequence")

    def flow_plain(self, stop_at_colon: bool = False) -> Scalar:
        start = self.pos
        if self.is_sequence_entry(self.pos):
            self.fail("block sequence inside a flow collection")
        self.check_plain_start(start)
        depth = 0
        index = start
        while index < len(self.text):
            char = self.text[index]
            if char == "\n":
                break
            if char == "#" and index > start and self.text[index - 1] == " ":
                break
            if char == ":" and (index + 1 >= len(self.text)
                                or self.text[index + 1] in " \n,]}"):
                if not stop_at_colon:
                    self.fail("':' inside a flow value; quote the value", index)
                break
            if char == "(":
                depth += 1
            elif char == ")":
                depth = max(0, depth - 1)
            elif char == "," and depth:
                self.fail("comma inside parentheses in a flow value; quote the value "
                          "(YAML would split it)", index)
            if char in ",]}":
                break
            if char in "[{?":
                self.fail(f"'{char}' inside a flow value; quote the value", index)
            index += 1
        raw = self.text[start:index].rstrip(" ")
        if not raw:
            self.fail("expected a value")
        _no_tabs(self, raw, start)
        self.pos = start + len(raw)
        return Scalar(self.loc(start), raw)
