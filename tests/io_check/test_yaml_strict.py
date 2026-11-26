"""Strict YAML subset parser: accepted documents, rejected constructs, locations."""
from pathlib import Path
import re
import sys
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from daveos_io.diagnostics import IoError  # noqa: E402
from daveos_io.yaml_strict import Mapping, Scalar, loads, to_python  # noqa: E402

try:  # Optional differential check against a full YAML implementation.
    import yaml as reference_yaml
except ImportError:  # pragma: no cover - depends on the environment
    reference_yaml = None


def parse(text):
    return loads(textwrap.dedent(text).lstrip("\n"), "t.yaml")


ACCEPTED = {
    "block mapping and nesting": ("""
        schema: daveos-io/1
        devices:
          i2c1:
            compatible: st/stm32-i2c   # trailing comment
            rate: 100 kHz
        """, {"schema": "daveos-io/1",
              "devices": {"i2c1": {"compatible": "st/stm32-i2c", "rate": "100 kHz"}}}),
    "sequence at parent indent": ("""
        include:
        - a.io.yaml
        - b.io.yaml
        next: x
        """, {"include": ["a.io.yaml", "b.io.yaml"], "next": "x"}),
    "indented sequence with compact mappings": ("""
        convert:
          - divider: {r_top: 10 kohm, r_bottom: ntc}
          - ntc_beta:
              r0: 10 kohm
              beta: 3950 K
          - from: adc0.ch[0]
            unit: V
        """, {"convert": [{"divider": {"r_top": "10 kohm", "r_bottom": "ntc"}},
                          {"ntc_beta": {"r0": "10 kohm", "beta": "3950 K"}},
                          {"from": "adc0.ch[0]", "unit": "V"}]}),
    "flow collections across lines": ("""
        pins: {scl: PB8,
               sda: PB9}   # comment
        range: [-40 degC,
                125 degC]
        empty: []
        none: {}
        """, {"pins": {"scl": "PB8", "sda": "PB9"}, "range": ["-40 degC", "125 degC"],
              "empty": [], "none": {}}),
    "scalars stay strings": ("""
        a: 0x68
        b: yes
        c: 1e3
        d: ~
        e: 02:00:3d:14:5b:ab
        f: (1.7288 V - 0.4 V) / 2.048 V
        g: i2c1 @ 0x68
        h: http://example
        """, {"a": "0x68", "b": "yes", "c": "1e3", "d": "~", "e": "02:00:3d:14:5b:ab",
              "f": "(1.7288 V - 0.4 V) / 2.048 V", "g": "i2c1 @ 0x68",
              "h": "http://example"}),
    "quoted scalars": ("""
        a: 'it''s # not a comment'
        b: "tab\\tnew\\u0041"
        "quoted key": 'x: y'
        c: {k: "min(a, b)", "j": 'p[0]'}
        """, {"a": "it's # not a comment", "b": "tab\tnewA", "quoted key": "x: y",
              "c": {"k": "min(a, b)", "j": "p[0]"}}),
    "flow items in block sequences": ("""
        overlays:
          - {set: {node: a, rate: 1}}
          - [x, y]
          - {delete: {node: b}, note: c}
        """, {"overlays": [{"set": {"node": "a", "rate": "1"}}, ["x", "y"],
                           {"delete": {"node": "b"}, "note": "c"}]}),
    "nested sequences": ("""
        a:
          - - x
            - y
          - [z]
        """, {"a": [["x", "y"], ["z"]]}),
}

REJECTED = {
    "anchor": ("a: &x 1\n", 1, 4, "anchors"),
    "alias": ("a: 1\nb: *x\n", 2, 4, "aliases"),
    "tag": ("a: !!str 1\n", 1, 4, "tags"),
    "merge key": ("a: {x: 1}\nb:\n  <<: 1\n", 3, 3, "merge keys"),
    "flow merge key": ("a: {<<: 1}\n", 1, 5, "merge keys"),
    "block scalar": ("a: |\n  text\n", 1, 4, "block scalars"),
    "folded scalar": ("a: >\n  text\n", 1, 4, "block scalars"),
    "complex key": ("? a\n: b\n", 1, 1, "complex keys"),
    "document marker": ("---\na: 1\n", 1, 1, "document markers"),
    "directive": ("%YAML 1.2\na: 1\n", 1, 1, "directives"),
    "tab indent": ("a:\n\tb: 1\n", 2, 1, "tab"),
    "duplicate key": ("a: 1\nb: 2\na: 3\n", 3, 1, "duplicate key 'a'"),
    "duplicate flow key": ("a: {x: 1, x: 2}\n", 1, 11, "duplicate key 'x'"),
    "empty value": ("a:\nb: 1\n", 1, 1, "has no value"),
    "empty document": ("# only a comment\n", 1, 1, "empty document"),
    "colon in plain value": ("a: b: c\n", 1, 5, "quote the value"),
    "comma in flow value": ("a: {c: microchip,mcp3425, b: x}\n", 1, 18,
                            "expected ':' after key 'mcp3425'"),
    "parenthesised comma in flow": ("a: {g: min(1, 2)}\n", 1, 13, "comma inside parentheses"),
    "brackets in flow value": ("a: {from: adc.ch[0]}\n", 1, 17, "'[' inside a flow value"),
    "single pair in flow sequence": ("a: [x: 1]\n", 1, 6, "single-pair mappings"),
    "trailing comma": ("a: [1, 2, ]\n", 1, 11, "trailing comma"),
    "unterminated flow": ("a: {x: 1\n", 1, 4, "unterminated flow mapping"),
    "unterminated quote": ("a: 'x\n", 1, 4, "unterminated quoted scalar"),
    "bad indentation": ("a:\n  b: 1\n    c: 2\n", 3, 5, "unexpected indentation"),
    "sequence on key line": ("a: - 1\n", 1, 4, "sequence cannot start"),
    "flow key without value": ("a: {x}\n", 1, 5, "expected ':' after key 'x'"),
    "content after flow": ("a: [1] x\n", 1, 8, "unexpected 'x' after value"),
    "indented document": ("  a: 1\n", 1, 3, "column 1"),
    "reserved indicator": ("a: @x\n", 1, 4, "reserved indicator"),
}


class Accepted(unittest.TestCase):
    def test_documents(self):
        for name, (text, expected) in ACCEPTED.items():
            with self.subTest(name):
                self.assertEqual(to_python(parse(text)), expected)

    @unittest.skipIf(reference_yaml is None, "PyYAML not installed")
    def test_same_meaning_as_reference_yaml(self):
        # BaseLoader keeps every scalar a string, matching our typing rule.
        for name, (text, _) in ACCEPTED.items():
            with self.subTest(name):
                source = textwrap.dedent(text).lstrip("\n")
                self.assertEqual(to_python(loads(source)),
                                 reference_yaml.load(source, Loader=reference_yaml.BaseLoader))

    def test_locations(self):
        node = parse("""
            devices:
              adc0: {bus: i2c1 @ 0x68}
            """)
        self.assertIsInstance(node, Mapping)
        devices = node.get("devices")
        key = devices.key("adc0")
        bus = devices.get("adc0").get("bus")
        self.assertEqual((key.location.line, key.location.column), (2, 3))
        self.assertIsInstance(bus, Scalar)
        self.assertEqual((bus.location.line, bus.location.column), (2, 15))
        self.assertEqual(str(bus.location), "t.yaml:2:15")

    def test_quoted_flag(self):
        node = parse("a: '1'\nb: 1\n")
        self.assertTrue(node.get("a").quoted)
        self.assertFalse(node.get("b").quoted)

    def test_design_examples_parse(self):
        """Every YAML example in the design documents is valid in this subset."""
        for name in ("docs/design/io.md", "docs/design/io-plan.md"):
            text = (ROOT / name).read_text(encoding="utf-8")
            for match in re.finditer(r"```yaml\n(.*?)```", text, re.S):
                line = text[:match.start()].count("\n") + 2
                with self.subTest(f"{name}:{line}"):
                    loads(textwrap.dedent(match.group(1)), f"{name}:{line}")


class Rejected(unittest.TestCase):
    def test_constructs(self):
        for name, (text, line, column, message) in REJECTED.items():
            with self.subTest(name):
                with self.assertRaises(IoError) as raised:
                    loads(text, "bad.yaml")
                diagnostic = raised.exception.diagnostics[0]
                self.assertIn(message, diagnostic.message)
                self.assertEqual((diagnostic.location.line, diagnostic.location.column),
                                 (line, column), str(diagnostic))

    def test_duplicate_points_at_first_definition(self):
        with self.assertRaises(IoError) as raised:
            loads("a: 1\na: 2\n", "dup.yaml")
        text = str(raised.exception)
        self.assertIn("dup.yaml:2:1: error: duplicate key 'a'", text)
        self.assertIn("dup.yaml:1:1: note: first defined here", text)

    def test_comma_note_names_the_previous_value(self):
        with self.assertRaises(IoError) as raised:
            loads("a: {compatible: microchip,mcp3425, bus: x}\n", "c.yaml")
        self.assertIn("the ',' ended the value of 'compatible'", str(raised.exception))

    def test_nesting_limit(self):
        with self.assertRaises(IoError):
            loads("a: " + "[" * 100 + "]" * 100 + "\n")


class Robustness(unittest.TestCase):
    def test_mutations_never_crash(self):
        """Corrupted documents either parse or raise a located IoError."""
        import random
        rng = random.Random(1234)
        alphabet = " \n\t:-#,[]{}'\"&*!|>?%@x0"
        sources = [textwrap.dedent(text).lstrip("\n") for text, _ in ACCEPTED.values()]
        for _ in range(5000):
            text = list(rng.choice(sources))
            for _ in range(rng.randint(1, 4)):
                index = rng.randrange(len(text) + 1)
                operation = rng.randrange(3)
                if operation == 0:
                    text.insert(index, rng.choice(alphabet))
                elif operation == 1 and index < len(text):
                    del text[index]
                elif index < len(text):
                    text[index] = rng.choice(alphabet)
            source = "".join(text)
            try:
                ours = to_python(loads(source, "m.yaml"))
            except IoError as problem:
                self.assertTrue(problem.diagnostics[0].location is not None, source)
                continue
            if reference_yaml is not None:
                # Anything accepted must mean the same to a full YAML parser.
                try:
                    theirs = reference_yaml.load(source, Loader=reference_yaml.BaseLoader)
                except reference_yaml.YAMLError:
                    self.fail(f"accepted invalid YAML: {source!r}")
                self.assertEqual(ours, theirs, repr(source))

if __name__ == "__main__":
    unittest.main()
