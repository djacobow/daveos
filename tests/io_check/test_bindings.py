"""Interfaces table, property specs and binding loading/discovery."""
from pathlib import Path
import shutil
import sys
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from daveos_io.bindings import discover, load_binding, load_interfaces  # noqa: E402
from daveos_io.diagnostics import IoError  # noqa: E402
from daveos_io.units import format_quantity  # noqa: E402

WORK = ROOT / "build" / "io_check_bindings"
INTERFACES = load_interfaces()

GOOD = """
    binding: daveos-io-binding/1
    compatible: microchip/mcp3425
    description: 16-bit delta-sigma ADC
    driver: {type: daveos::drivers::Mcp3425, header: drivers/mcp3425.h, dependency: daveos-drivers}
    properties:
      gain: {type: int, enum: [1, 2, 4, 8], default: 1}
      resolution: {type: int, enum: [12, 14, 16], default: 16}
    consumes:
      bus:
        interface: i2c
        attachment: {address: {min: 0x68, max: 0x6f}}
        requires: {max_rate: 400 kHz, max_write: 1 bytes, max_read: 3 bytes}
      ready:
        interface: gpio-in
        optional: true
        without: [ready_interrupt]
        shared: true
    provides:
      ch:
        interface: analog-in
        count: 1
        capabilities: {bits: $resolution, signed: true, full_scale: 2.048 V}
    """


def write(case, name, text):
    directory = WORK / case
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")
    return path


def mutate(old, new):
    """Replace text in GOOD, written with GOOD's dedented indentation."""
    text = textwrap.dedent(GOOD).lstrip("\n")
    old, new = _reindent(old), _reindent(new)
    assert old in text, old
    return text.replace(old, new, 1)


def _reindent(text):
    # Test snippets are written at GOOD's source indentation (4 extra spaces).
    return "\n".join(line[4:] if line.startswith("    ") else line
                     for line in text.split("\n"))


class Interfaces(unittest.TestCase):
    def test_table(self):
        i2c = INTERFACES["i2c"]
        self.assertEqual(i2c.multiplicity, "multi_drop")
        self.assertEqual(i2c.key, "address")
        self.assertEqual(i2c.attachment["address"].maximum, 0x77)
        self.assertEqual(i2c.requirements["max_rate"].relation, "<=")
        self.assertEqual(INTERFACES["gpio"].satisfies, ["gpio-in", "gpio-out"])
        self.assertEqual(INTERFACES["gpio"].capabilities["line"].values,
                         ["deferred", "immediate"])

    def test_bad_interfaces(self):
        base = "schema: daveos-io-interfaces/1\ninterfaces:\n"
        cases = {
            "no key": "  x: {multiplicity: multi_drop, attachment: {a: {type: int}}}\n",
            "bad multiplicity": "  x: {multiplicity: lots}\n",
            "unknown capability": ("  x: {multiplicity: exclusive, requirements: "
                                   "{r: {capability: c, relation: '=='}}}\n"),
            "ordered bool": ("  x: {multiplicity: exclusive, capabilities: {c: {type: bool}}, "
                             "requirements: {r: {capability: c, relation: '>='}}}\n"),
            "unknown satisfies": "  x: {multiplicity: exclusive, satisfies: [y]}\n",
        }
        for name, text in cases.items():
            with self.subTest(name):
                with self.assertRaises(IoError):
                    load_interfaces(write("interfaces", "interfaces.yaml", base + text))


class Bindings(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(WORK, ignore_errors=True)

    def test_good_binding(self):
        binding = load_binding(write("good", "mcp3425.binding.yaml", GOOD), INTERFACES)
        self.assertEqual(binding.compatible, "microchip/mcp3425")
        self.assertEqual(binding.driver.type, "daveos::drivers::Mcp3425")
        self.assertEqual(binding.properties["gain"].default, 1)
        bus = binding.consumes["bus"]
        self.assertEqual(bus.attachment["address"].minimum, 0x68)
        self.assertEqual(format_quantity(bus.requires["max_rate"]), "400 kHz")
        self.assertTrue(binding.consumes["ready"].optional)
        self.assertEqual(binding.consumes["ready"].without, ["ready_interrupt"])
        self.assertIn("bits", binding.provides["ch"].capabilities)
        self.assertTrue(binding.path.endswith("good/mcp3425.binding.yaml"))

    def test_mcu_resources(self):
        text = """
            binding: daveos-io-binding/1
            compatible: st/stm32h563zi
            resources:
              pins: [PA0-PA3, PB8, PB9]
              instances: [I2C1, SPI1]
            provides:
              gpio:
                interface: gpio
                names: [PA0-PA3, PB8, PB9]
                capabilities: {line: immediate, switchable: true}
            """
        binding = load_binding(write("mcu", "mcu.binding.yaml", text), INTERFACES)
        self.assertEqual(binding.pins, ["PA0", "PA1", "PA2", "PA3", "PB8", "PB9"])
        self.assertEqual(binding.instances, ["I2C1", "SPI1"])
        self.assertEqual(binding.provides["gpio"].names[-1], "PB9")

    def test_errors(self):
        cases = {
            "missing format": (mutate("binding: daveos-io-binding/1\n", ""),
                               "a binding starts with"),
            "bad compatible": (mutate("microchip/mcp3425", "Microchip,MCP3425"),
                               "must look like vendor/part"),
            "unknown key": (mutate("description:", "summary:"), "unknown key 'summary'"),
            "unknown interface": (mutate("interface: i2c", "interface: i3c"),
                                  "unknown interface 'i3c'"),
            "unknown requirement": (mutate("max_rate: 400 kHz", "speed: 400 kHz"),
                                    "no requirement 'speed'"),
            "requirement type": (mutate("max_rate: 400 kHz", "max_rate: 400 ms"),
                                 "expected frequency, got time"),
            "unknown capability": (mutate("signed: true", "signedness: true"),
                                   "no capability 'signedness'"),
            "capability type": (mutate("full_scale: 2.048 V", "full_scale: 2.048 A"),
                                "expected voltage, got current"),
            "unknown reference": (mutate("bits: $resolution", "bits: $bitz"),
                                  "unknown property '$bitz'"),
            "unknown attachment field": (mutate("{address: {min", "{addr: {min"),
                                         "no attachment field 'addr'"),
            "narrowing outside interface": (mutate("max: 0x6f", "max: 0x80"),
                                            "exceeds the maximum"),
            "span on gpio": (mutate("        shared: true\n",
                                    "        shared: true\n        span: 2\n"),
                             "'span' applies to i2c"),
            "without needs optional": (mutate("        optional: true\n", ""),
                                       "'without' needs 'optional: true'"),
            "shared on i2c": (mutate("        interface: i2c\n",
                                     "        interface: i2c\n        shared: true\n"),
                              "'shared' applies to shared_read"),
            "bad property type": (mutate("type: int, enum: [12", "type: integer, enum: [12"),
                                  "unknown type 'integer'"),
            "default not in enum": (mutate("default: 16", "default: 15"),
                                    "15 is not one of"),
            "required with default": (mutate("enum: [1, 2, 4, 8], default: 1",
                                             "enum: [1, 2, 4, 8], required: true, default: 1"),
                                      "required property has no default"),
            "port clashes with property": (mutate("      ch:\n", "      gain:\n"),
                                           "clashes with a property"),
            "count and names": (mutate("count: 1", "count: 1\n        names: [PA0]"),
                                "either 'count' or 'names'"),
        }
        for name, (text, message) in cases.items():
            with self.subTest(name):
                with self.assertRaises(IoError) as raised:
                    load_binding(write("bad", "x.binding.yaml", text), INTERFACES)
                diagnostic = raised.exception.diagnostics[0]
                self.assertIn(message, diagnostic.message)
                self.assertIsNotNone(diagnostic.location)

    def test_property_spec_errors(self):
        cases = {
            "min above max": ("{type: frequency, min: 2 MHz, max: 1 MHz}", "min exceeds max"),
            "enum on bool": ("{type: bool, enum: [true]}", "does not apply to type bool"),
            "values without enum type": ("{type: int, values: [a]}", "'values' applies"),
            "enum missing values": ("{type: enum}", "needs 'values'"),
            "duplicate enum value": ("{type: enum, values: [a, a]}", "duplicate enum value"),
            "min on string": ("{type: string, min: 1}", "does not apply to type string"),
            "difference on int": ("{type: int, difference: true}", "applies to quantities"),
            "no type": ("{default: 1}", "has no type"),
        }
        for name, (spec, message) in cases.items():
            with self.subTest(name):
                text = mutate("      gain: {type: int, enum: [1, 2, 4, 8], default: 1}",
                              f"      gain: {spec}")
                with self.assertRaises(IoError) as raised:
                    load_binding(write("spec", "x.binding.yaml", text), INTERFACES)
                self.assertIn(message, raised.exception.diagnostics[0].message)

    def test_pin_lists(self):
        for pins, message in (("[PA3-PA1]", "must stay within one port"),
                              ("[PA0-PB2]", "must stay within one port"),
                              ("[PA1, PA0-PA2]", "duplicate pin 'PA1'"),
                              ("[pa1]", "invalid pin")):
            with self.subTest(pins):
                text = (f"binding: daveos-io-binding/1\ncompatible: st/x\n"
                        f"resources: {{pins: {pins}}}\n")
                with self.assertRaises(IoError) as raised:
                    load_binding(write("pins", "x.binding.yaml", text), INTERFACES)
                self.assertIn(message, raised.exception.diagnostics[0].message)

    def test_discovery(self):
        first = write("one", "mcp3425.binding.yaml", GOOD)
        write("one", "notes.yaml", "not: a binding\n")  # ignored: wrong suffix
        found = discover([first.parent], INTERFACES)
        self.assertEqual(list(found), ["microchip/mcp3425"])
        second = write("two", "copy.binding.yaml", GOOD)
        with self.assertRaises(IoError) as raised:
            discover([first.parent, second.parent], INTERFACES)
        text = str(raised.exception)
        self.assertIn("duplicate compatible 'microchip/mcp3425'", text)
        self.assertIn("note: first defined here", text)
        with self.assertRaises(IoError) as raised:
            discover([WORK / "missing"], INTERFACES)
        self.assertIn("binding directory not found", str(raised.exception))

    def test_discovery_reports_every_bad_binding(self):
        write("many", "a.binding.yaml", mutate("interface: i2c", "interface: i3c"))
        write("many", "b.binding.yaml", mutate("microchip/mcp3425", "BAD"))
        with self.assertRaises(IoError) as raised:
            discover([WORK / "many"], INTERFACES)
        self.assertEqual(len(raised.exception.diagnostics), 2)


class DesignExamples(unittest.TestCase):
    def test_binding_examples_load(self):
        """Binding examples in the design document are valid bindings."""
        import re
        text = (ROOT / "docs/design/io.md").read_text(encoding="utf-8")
        examples = [match.group(1) for match in re.finditer(r"```yaml\n(.*?)```", text, re.S)
                    if "\nbinding: daveos-io-binding/1" in "\n" + match.group(1)]
        self.assertGreaterEqual(len(examples), 2)
        for index, example in enumerate(examples):
            with self.subTest(index):
                load_binding(write("design", f"example{index}.binding.yaml", example), INTERFACES)

if __name__ == "__main__":
    unittest.main()
