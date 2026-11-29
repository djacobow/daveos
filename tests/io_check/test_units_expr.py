"""Units table and exact expression evaluation."""
from fractions import Fraction
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from tasuki_io.diagnostics import IoError, Location  # noqa: E402
from tasuki_io.expr import evaluate  # noqa: E402
from tasuki_io.units import Quantity, UnitTable, table  # noqa: E402

UNITS = table()


def q(text, resolve=None):
    return evaluate(text, Location("t.yaml", 3, 10), resolve)


def dim(name):
    return UNITS.quantity(name)


class Units(unittest.TestCase):
    def test_table_loads_and_is_consistent(self):
        self.assertEqual(UNITS.unit("kHz").scale, 1000)
        self.assertEqual(UNITS.unit("µs"), UNITS.unit("us"))
        self.assertEqual(UNITS.unit("kohm").dimension, dim("resistance"))
        # Derived dimensions agree with their definitions: V / A is ohms.
        volt, amp = UNITS.unit("V").dimension, UNITS.unit("A").dimension
        self.assertEqual(tuple(a - b for a, b in zip(volt, amp)), dim("resistance"))
        self.assertTrue(UNITS.unit("degC").affine)

    def test_bad_tables(self):
        cases = {
            "unknown parent": "dimensions: [time]\nquantities: {}\nunits:\n  ms: {of: s}\n",
            "unknown base": "dimensions: [time]\nquantities: {}\nunits:\n  s: {dimension: {tme: 1}}\n",
            "duplicate alias": ("dimensions: [time]\nquantities: {}\nunits:\n"
                                "  s: {dimension: {time: 1}}\n  t: {of: s, aliases: [s]}\n"),
        }
        directory = ROOT / "build" / "io_check_units"
        directory.mkdir(parents=True, exist_ok=True)
        for name, text in cases.items():
            with self.subTest(name):
                path = directory / "units.yaml"
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(IoError):
                    UnitTable(path)


class Expressions(unittest.TestCase):
    def test_literals(self):
        self.assertEqual(q("100 kHz"), Quantity(Fraction(100000), dim("frequency")))
        self.assertEqual(q("0x68").value, 0x68)
        self.assertEqual(q("0b1010").value, 10)
        self.assertEqual(q("64_000_000").value, 64000000)
        self.assertEqual(q("1e3").value, 1000)
        self.assertEqual(q(".5").value, Fraction(1, 2))
        self.assertEqual(q("3.1448 V").value, Fraction("3.1448"))
        self.assertEqual(q("96 bytes").dimension, dim("information"))

    def test_exact_arithmetic(self):
        gain = q("(1.7288 V - 0.4 V) / 2.048 V")
        self.assertEqual(gain.value, Fraction("1.3288") / Fraction("2.048"))
        self.assertTrue(gain.dimensionless())
        self.assertEqual(q("1/16").value, Fraction(1, 16))
        self.assertEqual(q("2^(16 - 12)").value, 16)
        self.assertEqual(q("-2^2").value, -4)
        self.assertEqual(q("100 percent").value, 1)
        self.assertEqual(q("1 MHz * 1 us").value, 1)

    def test_dimensions_combine(self):
        self.assertEqual(q("3.3 V / 10 kohm").dimension, dim("current"))
        self.assertEqual(q("1 / 10 ms").dimension, dim("frequency"))

    def test_functions(self):
        self.assertEqual(q("min(3 V, 2 V, 5 V)").value, 2)
        self.assertEqual(q("max(1 ms, 1 us)").value, Fraction(1, 1000))
        self.assertEqual(q("clamp(7, 0, 5)").value, 5)
        self.assertEqual(q("abs(-3 Pa)").value, 3)

    def test_references(self):
        values = {"gain": Quantity(Fraction(2), dim("dimensionless"))}

        def resolve(name, location):
            if name not in values:
                raise IoError([])
            return values[name]
        self.assertEqual(q("2.048 V / $gain", resolve).value, Fraction("1.024"))

    def test_affine_temperature(self):
        absolute = q("25 degC")
        self.assertEqual(absolute.value, Fraction("298.15"))
        self.assertIsNotNone(absolute.affine)
        self.assertEqual(UNITS.convert(absolute, "degC", None), 25)
        # The same literal read as a difference is 25 K.
        delta = UNITS.as_difference(absolute)
        self.assertEqual(delta.value, 25)
        self.assertEqual(UNITS.convert(delta, "degC", None, difference=True), 25)
        self.assertEqual(UNITS.convert(q("-40 degC"), "K", None), Fraction("233.15"))
        self.assertEqual(UNITS.convert(q("-40 degC"), "degC", None), -40)
        self.assertEqual(q("-2^2").value, -4)
        self.assertEqual(q("-3 V").value, -3)

    def test_convert(self):
        self.assertEqual(UNITS.convert(q("1.2 MHz"), "kHz", None), 1200)
        with self.assertRaises(IoError):
            UNITS.convert(q("10 ms"), "Hz", None)

    def test_errors_with_locations(self):
        cases = {
            "10 ms + 1 V": (16, "cannot add voltage to time"),
            "1 / 0": (12, "division by zero"),
            "5 parsecs": (12, "unknown unit 'parsecs'"),
            "2^(1/2)": (11, "dimensionless integer"),
            "2^100": (11, "exponent beyond"),
            "(1 V) mV": (16, "a unit must follow a number"),
            "V": (10, "needs a number"),
            "foo": (10, "unknown name 'foo'"),
            "25 degC + 1 K": (18, "affine unit"),
            "2 * 25 degC": (12, "affine unit"),
            "min(1 V)": (10, "at least 2"),
            "min(1 V, 1 A)": (10, "same dimension"),
            "clamp(1, 5, 0)": (10, "lower bound"),
            "1 +": (13, "expected a value"),
            "(1": (12, "expected ')'"),
            "1 2": (12, "unexpected '2'"),
            "": (10, "empty expression"),
            "1 # 2": (12, "unexpected character '#'"),
            "$x": (10, "cannot be used here"),
            "0x": (10, "malformed number"),
            "2^64 * 2^64": (15, "out of range"),
            "1.2.3": (10, "malformed number"),
        }
        for text, (column, message) in cases.items():
            with self.subTest(text):
                with self.assertRaises(IoError) as raised:
                    q(text)
                diagnostic = raised.exception.diagnostics[0]
                self.assertIn(message, diagnostic.message)
                self.assertEqual(diagnostic.location.column, column, str(diagnostic))
                self.assertEqual(diagnostic.location.line, 3)


if __name__ == "__main__":
    unittest.main()
