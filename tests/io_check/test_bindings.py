"""Interfaces table, property specs and binding loading/discovery."""
from pathlib import Path
import shutil
import sys
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from daveos_io.bindings import (discover, extract_blocks, load_header, repository_dirs,  # noqa: E402
                                load_interfaces)
from daveos_io.diagnostics import IoError  # noqa: E402
from daveos_io.units import format_quantity  # noqa: E402

WORK = ROOT / "build" / "io_check_bindings"
INTERFACES = load_interfaces()

GOOD = """
    compatible: microchip/mcp3425
    description: 16-bit delta-sigma ADC
    driver: {type: daveos::drivers::Mcp3425, dependency: daveos-drivers}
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


def header(case, name, *bindings):
    """A C++ header with each YAML binding embedded after #pragma once."""
    body = "".join("// clang-format off\n/* daveos-io-binding/1\n"
                   + textwrap.dedent(text).strip("\n") + "\n*/\n// clang-format on\n\n"
                   for text in bindings)
    return write(case, name, "#pragma once\n\n" + body + "namespace x {}\n")


def load(case, name, text):
    bindings = load_header(header(case, name, text), INTERFACES)
    assert len(bindings) == 1
    return bindings[0]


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
        binding = load("good", "mcp3425.h", GOOD)
        self.assertEqual(binding.compatible, "microchip/mcp3425")
        self.assertEqual(binding.driver.type, "daveos::drivers::Mcp3425")
        self.assertEqual(binding.properties["gain"].default, 1)
        bus = binding.consumes["bus"]
        self.assertEqual(bus.attachment["address"].minimum, 0x68)
        self.assertEqual(format_quantity(bus.requires["max_rate"]), "400 kHz")
        self.assertTrue(binding.consumes["ready"].optional)
        self.assertEqual(binding.consumes["ready"].without, ["ready_interrupt"])
        self.assertIn("bits", binding.provides["ch"].capabilities)
        self.assertTrue(binding.path.endswith("good/mcp3425.h"))
        # The header is derived from the containing file when not given.
        self.assertTrue(binding.driver.header.endswith("good/mcp3425.h"))
        # Locations are the header's own line numbers (YAML starts on line 5).
        self.assertEqual(binding.location.line, 5)

    def test_mcu_resources(self):
        text = """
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
        binding = load("mcu", "mcu.h", text)
        self.assertEqual(binding.pins, ["PA0", "PA1", "PA2", "PA3", "PB8", "PB9"])
        self.assertEqual(binding.instances, ["I2C1", "SPI1"])
        self.assertEqual(binding.provides["gpio"].names[-1], "PB9")

    def test_errors(self):
        cases = {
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
                    load("bad", "x.h", text)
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
                    load("spec", "x.h", text)
                self.assertIn(message, raised.exception.diagnostics[0].message)

    def test_pin_lists(self):
        for pins, message in (("[PA3-PA1]", "must stay within one port"),
                              ("[PA0-PB2]", "must stay within one port"),
                              ("[PA1, PA0-PA2]", "duplicate pin 'PA1'"),
                              ("[pa1]", "invalid pin")):
            with self.subTest(pins):
                text = f"compatible: st/x\nresources: {{pins: {pins}}}\n"
                with self.assertRaises(IoError) as raised:
                    load("pins", "x.h", text)
                self.assertIn(message, raised.exception.diagnostics[0].message)

    def test_discovery(self):
        first = header("one", "mcp3425.h", GOOD)
        write("one", "notes.yaml", "compatible: x/y\n")  # ignored: not a header
        write("one", "plain.hpp", "#pragma once\n")      # no binding: fine
        found = discover([first.parent], INTERFACES)
        self.assertEqual(list(found), ["microchip/mcp3425"])
        second = header("two", "copy.hpp", GOOD)
        with self.assertRaises(IoError) as raised:
            discover([first.parent, second.parent], INTERFACES)
        text = str(raised.exception)
        self.assertIn("duplicate compatible 'microchip/mcp3425'", text)
        self.assertIn("note: first defined here", text)
        with self.assertRaises(IoError) as raised:
            discover([WORK / "missing"], INTERFACES)
        self.assertIn("binding directory not found", str(raised.exception))

    def test_discovery_reports_every_bad_binding(self):
        header("many", "a.h", mutate("interface: i2c", "interface: i3c"))
        header("many", "b.h", mutate("microchip/mcp3425", "BAD"))
        with self.assertRaises(IoError) as raised:
            discover([WORK / "many"], INTERFACES)
        self.assertEqual(len(raised.exception.diagnostics), 2)


class DesignExamples(unittest.TestCase):
    def test_binding_examples_load(self):
        """Binding examples in the design document are valid embedded bindings."""
        import re
        text = (ROOT / "docs/design/io.md").read_text(encoding="utf-8")
        examples = [match.group(1) for match in re.finditer(r"```cpp\n(.*?)```", text, re.S)
                    if "/* daveos-io-binding/1" in match.group(1)]
        self.assertGreaterEqual(len(examples), 2)
        for index, example in enumerate(examples):
            with self.subTest(index):
                path = write("design", f"example{index}.h", example)
                self.assertEqual(len(load_header(path, INTERFACES)), 1)


class Embedding(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(WORK, ignore_errors=True)

    def test_several_blocks_and_locations(self):
        path = header("multi", "bus.h", GOOD, mutate("microchip/mcp3425", "microchip/other"))
        bindings = load_header(path, INTERFACES)
        self.assertEqual([b.compatible for b in bindings],
                         ["microchip/mcp3425", "microchip/other"])
        self.assertGreater(bindings[1].location.line, bindings[0].location.line)
        blocks = extract_blocks(path)
        self.assertEqual(blocks[0][0], 5)

    def test_error_line_is_header_line(self):
        path = header("line", "x.h", mutate("interface: i2c", "interface: i3c"))
        with self.assertRaises(IoError) as raised:
            load_header(path, INTERFACES)
        location = raised.exception.diagnostics[0].location
        line = path.read_text().split("\n")[location.line - 1]
        self.assertIn("interface: i3c", line)

    def test_marker_errors(self):
        block = "/* daveos-io-binding/1\ncompatible: a/b\n*/\n"
        cases = {
            "no guard before": ("#pragma once\n" + block + "// clang-format on\n",
                                "must follow '// clang-format off'"),
            "no guard after": ("// clang-format off\n" + block + "int x;\n",
                               "must be followed by '// clang-format on'"),
            "unterminated": ("// clang-format off\n/* daveos-io-binding/1\ncompatible: a/b\n",
                             "unterminated binding block"),
            "inline close": ("// clang-format off\n/* daveos-io-binding/1\ncompatible: a/b */\n"
                             "// clang-format on\n", "'*/' must be alone"),
            "malformed marker": ("// clang-format off\n/*daveos-io-binding/1\n*/\n"
                                 "// clang-format on\n", "malformed binding marker"),
            "future version": ("// clang-format off\n/* daveos-io-binding/2\n*/\n"
                               "// clang-format on\n", "malformed binding marker"),
        }
        for name, (text, message) in cases.items():
            with self.subTest(name):
                with self.assertRaises(IoError) as raised:
                    extract_blocks(write("marker", "x.h", text))
                self.assertIn(message, raised.exception.diagnostics[0].message)

    def test_clang_format_leaves_blocks_alone(self):
        """The required guards really stop clang-format from reflowing the YAML."""
        executable = shutil.which("clang-format-15") or shutil.which("clang-format")
        if not executable:
            self.skipTest("clang-format not installed")
        import subprocess
        long_line = "  " + "description: " + "x" * 150
        path = header("format", "x.h", mutate("description: 16-bit delta-sigma ADC",
                                              long_line.strip()))
        before = path.read_text()
        result = subprocess.run([executable, f"--style=file:{ROOT / '.clang-format'}", str(path)],
                                capture_output=True, text=True, check=True)
        self.assertEqual(extract_blocks(path), extract_blocks(write("format", "y.h",
                                                                    result.stdout)))
        self.assertIn("x" * 150, result.stdout, before)


REPOSITORY_BINDINGS = [str(path.relative_to(ROOT)) for path in repository_dirs()] + [
    "platform/stm32h5", "platform/stm32h7"]


class RepositoryBindings(unittest.TestCase):
    def test_all_load(self):
        found = discover([ROOT / path for path in REPOSITORY_BINDINGS], INTERFACES)
        self.assertEqual(sorted(found), ["daveos/console", "daveos/file-transfer-tcp",
                                         "daveos/i2c-bitbang",
                                         "daveos/line-loopback", "daveos/lwip",
                                         "daveos/lwip-tcp", "daveos/ota-tcp",
                                         "daveos/remote-bus",
                                         "daveos/remote-bus-server", "daveos/stream-bridge",
                                         "microchip/mcp3425", "microchip/mcp4728", "nxp/nca9555", "solomon/ssd1306",
                                         "st/stm32-i2c", "st/stm32-spi", "st/stm32-usart",
                                         "st/stm32-usb", "st/stm32h503rb", "st/stm32h563zi",
                                         "st/stm32h755zi"])
        self.assertEqual(len(found["st/stm32h563zi"].pins), 114)
        self.assertIn("PB8", found["st/stm32h755zi"].provides["gpio"].names)
        self.assertEqual(found["solomon/ssd1306"].consumes["bus"].requires["max_write"].value, 129)

    def test_every_binding_is_discovered(self):
        """No embedded binding outside the directories the build passes in."""
        listed = {(ROOT / path).resolve() for path in REPOSITORY_BINDINGS}
        for directory in ("lib", "platform", "apps", "examples", "starters"):
            for path in (ROOT / directory).rglob("*"):
                if path.suffix not in (".h", ".hpp") or "third_party" in path.parts:
                    continue
                if "/* daveos-io-binding" not in path.read_text(encoding="utf-8",
                                                                 errors="replace"):
                    continue
                with self.subTest(str(path.relative_to(ROOT))):
                    self.assertIn(path.parent.resolve(), listed)

if __name__ == "__main__":
    unittest.main()
