"""io.json: written from a checked model, valid against its schema, loaded typed."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from daveos_io.elaborated import ModelFormatError, dumps, loads  # noqa: E402
from model_cases import signals  # noqa: E402

try:
    import jsonschema
except ImportError:  # pragma: no cover
    jsonschema = None

SCHEMA = json.loads((ROOT / "lib/io/schema/model.schema.json").read_text())
TEXT = """
    signals:
      button: {from: mcu.PC13, sample: {period: 20 ms}}
      led: {to: mcu.PB0, active: low, readback: true, sample: {period: 100 ms}}
      sense: {at: exp0.gpio.4, modes: [in, out], initial: in, sample: {period: 50 ms}}
      probe_V: {from: adc0.ch.0, unit: mV, range: [-2 V, 2 V], sample: {period: 100 ms}}
    """


class RoundTrip(unittest.TestCase):
    def setUp(self):
        self.model = signals(TEXT, {"board": "nucleo-h563zi"})
        self.text = dumps(self.model, {"mcu": 1, "i2c1": 2}, {"button": 7},
                          ["examples/x.io.yaml"])

    @unittest.skipIf(jsonschema is None, "jsonschema is not installed")
    def test_valid_against_schema(self):
        jsonschema.validate(json.loads(self.text), SCHEMA)

    def test_loads_what_the_checker_built(self):
        loaded = loads(self.text)
        self.assertEqual(loaded.inputs, ["examples/x.io.yaml"])
        self.assertEqual(loaded.build, {"board": "nucleo-h563zi"})
        self.assertEqual([n.path for n in loaded.nodes], self.model.order)
        i2c1 = next(n for n in loaded.nodes if n.path == "i2c1")
        self.assertEqual((i2c1.id, i2c1.properties["rate"], i2c1.generated),
                         (2, "80 kHz", True))
        adc0 = next(n for n in loaded.nodes if n.path == "adc0")
        self.assertEqual(adc0.connections[0].attachment, {"address": "0x68"})
        self.assertEqual(adc0.connections[0].provider, "i2c1.i2c")
        self.assertEqual([s.path for s in loaded.signals], list(self.model.signals))
        button = loaded.signal("button")
        self.assertEqual((button.id, button.direction, button.kind, button.period_s),
                         (7, "in", "level", 0.02))
        led = loaded.signal("led")
        self.assertEqual((led.kind, led.active_low, led.views), ("bool", True,
                                                                 ["level", "readback"]))
        self.assertIsNone(led.id)
        self.assertEqual(loaded.signal("sense").modes, ["in", "out"])
        probe = loaded.signal("probe_V")
        self.assertEqual((probe.unit, probe.range, probe.channel),
                         ("mV", [-2.0, 2.0], "adc0.ch.0"))
        self.assertEqual(loaded.domains[0].bus, "i2c1")
        self.assertEqual(loaded.domains[0].signals, ["probe_V"])
        self.assertAlmostEqual(loaded.domains[0].load, 0.06525)

    def test_rejects_a_mismatched_document(self):
        raw = json.loads(self.text)
        cases = {
            "format": lambda d: d["_meta"].update(format="other/1"),
            "missing field": lambda d: d["signals"][0].pop("kind"),
            "unknown field": lambda d: d["nodes"][0].update(colour="red"),
            "wrong type": lambda d: d["signals"][0].update(index="0"),
            "bool as int": lambda d: d["signals"][0].update(index=True),
            "null required": lambda d: d["nodes"][0].update(compatible=None),
            "top level": lambda d: d.update(extra=[]),
        }
        for name, change in cases.items():
            with self.subTest(name):
                document = json.loads(self.text)
                change(document)
                with self.assertRaises(ModelFormatError):
                    loads(json.dumps(document))
                if jsonschema is not None and name != "format":
                    with self.assertRaises(jsonschema.ValidationError):
                        jsonschema.validate(document, SCHEMA)
        self.assertEqual(raw, json.loads(self.text))


if __name__ == "__main__":
    unittest.main()
