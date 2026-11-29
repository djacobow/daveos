"""Signals: typing, presence (9), pipelines (10), sampling (11), resources, lock."""
from fractions import Fraction
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from tasuki_io import lock as io_lock  # noqa: E402
from tasuki_io.conversions import library  # noqa: E402
from tasuki_io.diagnostics import IoError  # noqa: E402
from tasuki_io.units import table  # noqa: E402
from model_cases import problem, signals  # noqa: E402

class Typing(unittest.TestCase):
    def test_kinds_directions_and_views(self):
        result = signals("""
            signals:
              button: {from: mcu.PC13, sample: {period: 20 ms}}
              led: {to: mcu.PB0, active: high, readback: true, sample: {period: 100 ms}}
              relay: {to: exp0.gpio.3, active: low}
              sense: {at: exp0.gpio.4, modes: [in, out], initial: in, sample: {period: 50 ms}}
              probe_V: {from: adc0.ch.0, unit: mV, sample: {period: 100 ms}}
              code: {from: adc0.ch.0, shared: true, sample: {period: 200 ms}}
            """.replace("probe_V: {", "probe_V: {shared: true, "))
        s = result.signals
        self.assertEqual([x.index for x in s.values()], list(range(6)))
        self.assertEqual((s["button"].direction, s["button"].kind), ("in", "level"))
        self.assertEqual((s["led"].kind, s["led"].active_low, s["led"].views),
                         ("bool", False, ["level", "readback"]))
        self.assertTrue(s["relay"].active_low)
        self.assertEqual(s["sense"].modes, ["in", "out"])
        self.assertEqual(s["probe_V"].kind, "quantity")
        self.assertEqual(s["probe_V"].volts_per_code, Fraction(2048, 1000) / 32768)
        self.assertEqual(s["probe_V"].views, ["raw", "volts", "float"])
        self.assertEqual(s["code"].kind, "int")
        self.assertEqual(s["code"].views, ["raw", "volts"])
        self.assertEqual(s["button"].period, Fraction(1, 50))

    def test_pipeline_types_through_conversions(self):
        result = signals("""
            signals:
              temp:
                from: adc0.ch.0
                unit: degC
                convert:
                  - divider: {r_top: 10 kohm, r_bottom: unknown, v_ref: 2.048 V}
                  - ntc_beta: {r0: 10 kohm, t0: 25 degC, beta: 3950 K}
                filter: {ewma: {alpha: 1/8, max_step: 2 K}}
                range: [-40 degC, 125 degC]
                sample: {period: 1 s}
            """)
        temp = result.signals["temp"]
        self.assertEqual([stage.signature.name for stage in temp.stages], ["divider", "ntc_beta"])
        self.assertEqual(temp.stages[1].values["t0"], Fraction(29815, 100))  # absolute
        self.assertEqual(temp.filter.values, {"alpha": Fraction(1, 8), "max_step": 2})
        self.assertEqual(temp.range, (Fraction(23315, 100), Fraction(39815, 100)))
        self.assertEqual(temp.stages[0].cpp(), "tasuki::io::convert::Divider{.r_top = "
                         "10000.0f, .r_bottom = 0.0f, .v_ref = 2.048f, .unknown_r_top = false}")

    def test_linear_binds_dimensions_from_arguments(self):
        stage = library().stage(_node("{linear: {gain: 1 / 10 mV, offset: -40}}"),
                                table().quantity("voltage"))
        self.assertEqual(stage.output, table().quantity("dimensionless"))
        self.assertEqual(stage.values, {"gain": Fraction(100), "offset": Fraction(-40)})


def _node(text):
    from tasuki_io.yaml_strict import loads
    return loads(f"x: {text}\n", "case").get("x")


class StartLevels(unittest.TestCase):
    """Outputs may start driven (`initial:`); on-chip lines are set up early."""

    def test_start_levels_and_early_lines(self):
        result = signals("""
            signals:
              power: {to: mcu.PA3, active: high, initial: on, settle: 10 ms}
              reset_n: {to: mcu.PA4, initial: low}
              relay: {to: exp0.gpio.3, active: low, initial: off}
              led: {to: mcu.PB0, active: high}
            """)
        power, reset_n, relay, led = (result.signals[n] for n in ("power", "reset_n", "relay", "led"))
        self.assertEqual((power.start, reset_n.start, relay.start, led.start),
                         (True, False, False, None))
        from tasuki_io.signals import describe
        self.assertIn("starts on, settles 10 ms, early", describe(power))
        self.assertEqual(power.settle, Fraction(1, 100))
        self.assertIn("starts off", describe(relay))
        self.assertNotIn("early", describe(relay))  # an expander pin: after exp0
        from tasuki_io.gen_cpp import generate
        header = generate(result, {}, "app", None, {}).split("kSignals", 1)[1]
        rows = {name: row for name in ("power", "reset_n", "relay", "led")
                for row in header.split("\n") if f'"{name}"' in row}
        self.assertIn(".early = true, .has_initial = true, .initial = true, "
                      ".settle_us = 10000", rows["power"])
        self.assertIn(".early = true, .has_initial = true, .initial = false", rows["reset_n"])
        self.assertIn(".has_initial = true, .initial = false", rows["relay"])
        self.assertNotIn(".early", rows["relay"])
        self.assertIn(".early = true", rows["led"])
        self.assertNotIn("has_initial", rows["led"])


class Rejected(unittest.TestCase):
    CASES = {
        "no channel": ("signals:\n  s: {sample: {period: 1 s}}\n", "exactly one of from:"),
        "two channels": ("signals:\n  s: {from: mcu.PA0, to: mcu.PA1}\n", "exactly one of from:"),
        "direction disagrees": ("signals:\n  s: {from: mcu.PA0, direction: out, sample: {period: 1 s}}\n",
                                "disagrees with from:"),
        "unknown key": ("signals:\n  s: {from: mcu.PA0, colour: red}\n", "unknown key 'colour'"),
        "input without period": ("signals:\n  s: {from: mcu.PA0}\n", "needs sample: {period"),
        "bool without polarity": ("signals:\n  s: {from: mcu.PA0, kind: bool, sample: {period: 1 s}}\n",
                                  "needs active: low or high"),
        "level with polarity": ("signals:\n  s: {from: mcu.PA0, active: low, kind: level, sample: {period: 1 s}}\n",
                                "remove active:"),
        "unit on a line": ("signals:\n  s: {from: mcu.PA0, unit: V, sample: {period: 1 s}}\n",
                           "'unit' applies to quantity signals"),
        "inout starts out": ("signals:\n  s: {at: exp0.gpio.1, modes: [in, out], initial: out, sample: {period: 1 s}}\n",
                             "would need a drive level"),
        "output start word": ("signals:\n  s: {to: mcu.PA0, active: high, initial: high}\n",
                              "initial for this bool output is on or off"),
        "level start word": ("signals:\n  s: {to: mcu.PA0, initial: on}\n",
                             "initial for this level output is high or low"),
        "settle without start": ("signals:\n  s: {to: mcu.PA0, active: high, settle: 1 ms}\n",
                                 "'settle' applies to an output with a start level"),
        "settle too long": ("signals:\n  s: {to: mcu.PA0, active: high, initial: on, settle: 1 s}\n",
                            "settle is between 0 and 100 ms"),
        "input start": ("signals:\n  s: {from: mcu.PA0, initial: on, sample: {period: 1 s}}\n",
                        "'initial' applies to outputs"),
        "readback on input": ("signals:\n  s: {from: mcu.PA0, readback: true, sample: {period: 1 s}}\n",
                              "readback applies to outputs"),
        "sampled output": ("signals:\n  s: {to: mcu.PA0, sample: {period: 1 s}}\n",
                           "sampled only for readback"),
        "analog output": ("signals:\n  s: {to: adc0.ch.0}\n", "analog-out provider"),
        "quantity without unit": ("signals:\n  s: {from: adc0.ch.0, convert: [], sample: {period: 1 s}}\n",
                                  "needs unit:"),
        "wrong unit": ("signals:\n  s: {from: adc0.ch.0, unit: ohm, sample: {period: 1 s}}\n",
                       "the pipeline gives voltage, but the unit 'ohm' is resistance"),
        "stage input mismatch": ("signals:\n  s: {from: adc0.ch.0, unit: K, convert: "
                                 "[{ntc_beta: {r0: 10 kohm, t0: 25 degC, beta: 3950 K}}], "
                                 "sample: {period: 1 s}}\n",
                                 "'ntc_beta' takes resistance, but its input is voltage"),
        "unknown conversion": ("signals:\n  s: {from: adc0.ch.0, unit: V, convert: [{log: {}}], "
                               "sample: {period: 1 s}}\n", "unknown conversion 'log'"),
        "two unknowns": ("signals:\n  s: {from: adc0.ch.0, unit: ohm, convert: "
                         "[{divider: {r_top: unknown, r_bottom: unknown, v_ref: 3.3 V}}], "
                         "sample: {period: 1 s}}\n", "exactly one of r_top, r_bottom"),
        "argument dimension": ("signals:\n  s: {from: adc0.ch.0, unit: ohm, convert: "
                               "[{divider: {r_top: 10 V, r_bottom: unknown, v_ref: 3.3 V}}], "
                               "sample: {period: 1 s}}\n", "'r_top' must be resistance"),
        "range dimension": ("signals:\n  s: {from: adc0.ch.0, unit: V, range: [0 A, 1 A], "
                            "sample: {period: 1 s}}\n", "range must be voltage"),
        "faster than conversion": ("signals:\n  s: {from: adc0.ch.0, sample: {period: 10 ms}}\n",
                                   "faster than 'adc0.ch' converts"),
        "two outputs on a line": ("signals:\n  a: {to: mcu.PA0}\n  b: {to: mcu.PA0}\n",
                                  "'mcu.PA0' is already used by 'signal a'"),
        "unshared readers": ("signals:\n  a: {from: mcu.PA0, sample: {period: 1 s}}\n"
                             "  b: {from: mcu.PA0, sample: {period: 1 s}}\n",
                             "every reader of a shared input"),
        "signal on a bus pin": ("signals:\n  a: {to: mcu.PB8}\n", "already used by 'i2c1.scl'"),
        "whole port": ("signals:\n  a: {to: exp0.gpio}\n", "choose a line"),
        "bus as channel": ("signals:\n  a: {from: i2c1, sample: {period: 1 s}}\n", None),
        "scale not yet": ("signals:\n  s: {from: adc0.ch.0, scale: 1 mV, sample: {period: 1 s}}\n",
                          "not implemented yet"),
    }

    def test_cases(self):
        for name, (text, message) in self.CASES.items():
            with self.subTest(name):
                shown = problem(text)
                if message is not None:
                    self.assertIn(message, shown)

    def test_absent_provider(self):
        devices = "devices:\n  adc0: {compatible: microchip/mcp3425, bus: i2c1 @ 0x68, when: board == nucleo-h755zi-q}\n"
        text = "signals:\n  v: {from: adc0.ch.0, sample: {period: 1 s}}\n"
        self.assertIn("not present in this build (check 9)",
                      problem(text, devices, {"board": "nucleo-h563zi"}))
        result = signals(text.replace("{from", "{optional: true, from"), {"board": "nucleo-h563zi"},
                         devices)
        self.assertNotIn("v", result.signals)
        self.assertIn("optional", result.description.removed_signals["v"].reason)

    def test_runtime_variants(self):
        devices = """
            variables:
              rev: {kind: runtime, values: [a, b]}
            devices:
              adc0: {compatible: microchip/mcp3425, bus: i2c1 @ 0x68, when: rev == b}
            """
        bad = "signals:\n  v: {from: adc0.ch.0, sample: {period: 1 s}}\n"
        self.assertIn("is present but its provider 'adc0' is not when rev=a",
                      problem(bad, devices))
        good = "signals:\n  v: {from: adc0.ch.0, when: rev == b, sample: {period: 1 s}}\n"
        self.assertIn("v", signals(good, None, devices).signals)

    def test_budget(self):
        def readers(count):
            return "signals:\n" + "".join(
                f"  s{i}: {{from: adc0.ch.0, shared: true, sample: {{period: 70 ms}}}}\n"
                for i in range(count))
        # One MCP3425 sample on the 80 kHz bus: 15 transactions and 43 bytes,
        # 58 x 9 bit times = 6.525 ms, so 9.3% of the bus every 70 ms.
        result = signals(readers(6))
        self.assertEqual(result.signals["s0"].cost, Fraction(58 * 9, 80000))
        self.assertEqual(len(result.warnings), 1)
        self.assertIn("sampling on 'i2c1' needs 55.9% of its time (above 50%)",
                      result.warnings[0].message)
        self.assertEqual(signals(readers(5)).warnings, [])
        self.assertIn("needs 83.9% of its time, above the 80% limit (check 11)",
                      problem(readers(9)))


class Identity(unittest.TestCase):
    def test_signals_get_their_own_ids(self):
        result = signals("signals:\n  a: {to: mcu.PA0}\n  b: {to: mcu.PA1}\n")
        lock = io_lock.Lock({"mcu": 1}, [], {"a": 1}, [2])
        with self.assertRaises(IoError) as raised:
            io_lock.check(result, lock, "io.lock", False)
        self.assertIn("signal 'b' (new) has no ID", str(raised.exception))
        updated, changed = io_lock.check(result, lock, "io.lock", True)
        self.assertTrue(changed)
        self.assertEqual(updated.signals, {"a": 1, "b": 3})  # 2 is retired
        text = updated.text()
        self.assertIn("signals:\n  a: 1\n  b: 3\n", text)
        self.assertIn("  signals: [2]", text)


DAC = """
    devices:
      dac0: {compatible: microchip/mcp4728, bus: i2c1 @ 0x60, gain: 2, full_scale: 4.096 V}
    """


class AnalogOutputs(unittest.TestCase):
    """MCP4728 configurations (no hardware: checked by the checker and host tests)."""

    def test_accepted(self):
        result = signals("""
            signals:
              valve_pct:
                to: dac0.ch.0
                unit: percent
                convert: [{linear: {gain: (1.7288 V - 0.4 V) / 100 percent, offset: 0.4 V}}]
                range: [0 percent, 100 percent]
                readback: true
                sample: {period: 100 ms}
              bias_V: {to: dac0.ch.1, unit: V}
              raw: {to: dac0.ch.3}
            """, devices=DAC)
        valve, bias, raw = (result.signals[n] for n in ("valve_pct", "bias_V", "raw"))
        self.assertEqual((valve.direction, valve.kind, valve.interface), ("out", "quantity",
                                                                          "analog-out"))
        self.assertEqual(valve.volts_per_code, Fraction(1, 1000))
        self.assertEqual(valve.max_code, 4095)
        self.assertEqual(valve.views, ["readback"])
        self.assertEqual(valve.range, (Fraction(0), Fraction(1)))
        self.assertEqual(valve.stages[0].output, table().quantity("voltage"))
        self.assertEqual((bias.kind, bias.stages), ("quantity", []))
        self.assertEqual((raw.kind, raw.views), ("uint", []))
        dac = result.devices["dac0"]
        self.assertEqual(dac.properties["vref"], "internal")
        self.assertEqual(dac.capabilities["ch"]["full_scale"].value, Fraction(4096, 1000))

    def test_generated_descriptor(self):
        from tasuki_io.gen_cpp import generate
        result = signals("""
            signals:
              valve_pct:
                to: dac0.ch.0
                unit: percent
                convert: [{linear: {gain: 1.3288 V / 100 percent, offset: 0.4 V}}]
                readback: true
                sample: {period: 100 ms}
            """, devices=DAC)
        text = generate(result, {}, "app", None, {})
        self.assertIn("using Dac0 = tasuki::drivers::Mcp4728<Platform>;", text)
        self.assertIn("Dac0 dac0{platform, I2c1::device<kDac0Bus>(i2c1), "
                      "tasuki::drivers::Mcp4728Reference::internal, 2};", text)
        self.assertIn("tasuki::io::Channel{dac0.channel(0)}", text)
        self.assertIn(".volts_per_code = 0.001f", text)
        self.assertIn(".inverse = &tasuki::io::convert::Inverse<", text)
        self.assertIn(".max_code = 4095", text)
        self.assertIn("tasuki::io::OutputRef<tasuki::io::units::Quantity<"
                      "tasuki::io::units::Dimension{0, 0, 0, 0, 0, 0}>, "
                      "tasuki::io::views::readback> valve_pct{0};", text)

    CASES = {
        "input on an output": ("signals:\n  s: {from: dac0.ch.0, sample: {period: 1 s}}\n",
                               "is an analog output; use to:"),
        "pipeline not to volts": ("signals:\n  s: {to: dac0.ch.0, unit: ohm}\n",
                                  "must end in voltage; from 'ohm' it gives resistance"),
        "filter on an output": ("signals:\n  s: {to: dac0.ch.0, unit: V, filter: {ewma: {alpha: 1/2}}}\n",
                                "'filter' does not apply to analog outputs"),
        "range on raw codes": ("signals:\n  s: {to: dac0.ch.0, range: [0, 10]}\n",
                               "'range' applies to quantity signals"),
        "kind mismatch": ("signals:\n  s: {to: dac0.ch.0, kind: quantity}\n",
                          "this channel takes uint"),
        "two writers": ("signals:\n  a: {to: dac0.ch.0}\n  b: {to: dac0.ch.0}\n",
                        "'dac0.ch.0' is already used by 'signal a'"),
        "channel out of range": ("signals:\n  s: {to: dac0.ch.4}\n", "index 4 is out of range"),
        "readback without period": ("signals:\n  s: {to: dac0.ch.0, readback: true}\n",
                                    "needs sample: {period"),
    }

    def test_rejected(self):
        for name, (text, message) in self.CASES.items():
            with self.subTest(name):
                self.assertIn(message, problem(text, DAC))

    def test_device_properties(self):
        for line, message in (
                ("dac0: {compatible: microchip/mcp4728, bus: i2c1 @ 0x60}",
                 "missing required property 'full_scale'"),
                ("dac0: {compatible: microchip/mcp4728, bus: i2c1 @ 0x60, gain: 3, full_scale: 2 V}",
                 "3 is not one of: 1, 2"),
                ("dac0: {compatible: microchip/mcp4728, bus: i2c1 @ 0x50, full_scale: 2 V}",
                 "below the minimum"),
                ("dac0: {compatible: microchip/mcp4728, bus: i2c1 @ 0x60, vref: external, full_scale: 2 V}",
                 "'external' is not one of: vdd, internal")):
            with self.subTest(message):
                self.assertIn(message, problem("", f"devices:\n  {line}\n"))


if __name__ == "__main__":
    unittest.main()
