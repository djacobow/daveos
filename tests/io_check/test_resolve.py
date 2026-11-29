"""Description resolution: includes, components, overlays, presence predicates."""
from pathlib import Path
import shutil
import sys
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from tasuki_io import predicate as pred  # noqa: E402
from tasuki_io.diagnostics import IoError, Location  # noqa: E402
from tasuki_io.resolve import parse_assignments, resolve  # noqa: E402
from tasuki_io.yaml_strict import to_python  # noqa: E402

WORK = ROOT / "build" / "io_check_resolve"


def files(case, **contents):
    directory = WORK / case
    shutil.rmtree(directory, ignore_errors=True)
    for name, text in contents.items():
        path = directory / name.replace("__", "/").replace("_dot_", ".")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")
    return directory


def values(node):
    return {name: to_python(entry.value) for name, entry in node.entries.items()}


BOARD = """
    schema: tasuki-io/1
    variables:
      board_rev: {kind: build, values: [a, b, c]}
      zone: {kind: runtime, values: [north, south]}
    devices:
      mcu: {compatible: st/stm32h563zi}
      i2c1: {compatible: st/stm32-i2c, instance: I2C1, scl: PB8, sda: PB9, rate: 80 kHz}
    """

SENSORS = """
    component: sensors
    params:
      bus: {interface: i2c}
      irq: {interface: gpio-in, optional: true}
    devices:
      adc: {compatible: microchip/mcp3425, bus: $bus @ 0x68}
      oled: {compatible: solomon/ssd1306, bus: $bus @ 0x3c, when: board_rev >= b}
    """


class Resolution(unittest.TestCase):
    def test_includes_components_and_order(self):
        directory = files("basic", board_dot_io_dot_yaml=BOARD,
                          parts__sensors_dot_io_dot_yaml=SENSORS,
                          app_dot_io_dot_yaml="""
            schema: tasuki-io/1
            include: [board.io.yaml]
            devices:
              extra: {compatible: microchip/mcp3425, bus: i2c1 @ 0x69}
            instances:
              front: {component: parts/sensors.io.yaml, bus: i2c1}
            """)
        description = resolve(directory / "app.io.yaml", {"board_rev": "b"})
        self.assertEqual(list(description.nodes),
                         ["mcu", "i2c1", "extra", "front.adc", "front.oled"])
        self.assertEqual(description.files, [
            "build/io_check_resolve/basic/app.io.yaml",
            "build/io_check_resolve/basic/board.io.yaml",
            "build/io_check_resolve/basic/parts/sensors.io.yaml"])
        adc = description.nodes["front.adc"]
        self.assertEqual(adc.compatible, "microchip/mcp3425")
        self.assertEqual(values(adc), {"bus": "$bus @ 0x68"})
        self.assertEqual(adc.scope.prefix, "front.")
        self.assertEqual(to_python(adc.scope.arguments["bus"][0]), "i2c1")
        self.assertIs(adc.scope.arguments["bus"][1], description.nodes["i2c1"].scope)
        self.assertEqual(adc.entries["bus"].defined.file,
                         "build/io_check_resolve/basic/parts/sensors.io.yaml")
        self.assertEqual(values(description.nodes["i2c1"])["rate"], "80 kHz")

    def test_build_presence(self):
        directory = files("presence", board_dot_io_dot_yaml=BOARD,
                          sensors_dot_io_dot_yaml=SENSORS, app_dot_io_dot_yaml="""
            schema: tasuki-io/1
            include: [board.io.yaml]
            instances:
              s: {component: sensors.io.yaml, bus: i2c1, when: features has sensors}
            devices:
              late: {compatible: x/y, when: zone == north and board_rev == c}
              never: {compatible: x/y, when: board == nucleo-h755zi-q}
            """)
        description = resolve(directory / "app.io.yaml",
                              {"board_rev": "a", "board": "nucleo-h563zi", "features": ["sensors"]})
        self.assertIn("s.adc", description.nodes)
        self.assertNotIn("s.oled", description.nodes)
        self.assertIn("board_rev >= b", description.removed["s.oled"].reason)
        self.assertNotIn("never", description.nodes)
        self.assertNotIn("late", description.nodes)  # board_rev == c is false
        description = resolve(directory / "app.io.yaml",
                              {"board_rev": "c", "board": "nucleo-h563zi", "features": []})
        self.assertNotIn("s.adc", description.nodes)  # instance when: is false
        late = description.nodes["late"]
        self.assertEqual(str(late.when), "zone == north")  # runtime residue
        self.assertIs(description.nodes["mcu"].when, True)

    def test_conditional_overlays(self):
        directory = files("conditional", board_dot_io_dot_yaml=BOARD, app_dot_io_dot_yaml="""
            schema: tasuki-io/1
            include: [board.io.yaml]
            overlays:
              - set: {node: i2c1, rate: 400 kHz}
                when: board_rev >= b
              - delete: {node: i2c1}
                when: board_rev == c
            """)
        rev_a = resolve(directory / "app.io.yaml", {"board_rev": "a"})
        self.assertEqual(values(rev_a.nodes["i2c1"])["rate"], "80 kHz")
        rev_b = resolve(directory / "app.io.yaml", {"board_rev": "b"})
        self.assertEqual(values(rev_b.nodes["i2c1"])["rate"], "400 kHz")
        rev_c = resolve(directory / "app.io.yaml", {"board_rev": "c"})
        self.assertNotIn("i2c1", rev_c.nodes)

    def test_overlays(self):
        directory = files("overlays", board_dot_io_dot_yaml=BOARD,
                          sensors_dot_io_dot_yaml=SENSORS, app_dot_io_dot_yaml="""
            schema: tasuki-io/1
            include: [board.io.yaml]
            instances:
              s: {component: sensors.io.yaml, bus: i2c1}
            overlays:
              - set: {node: i2c1, rate: 400 kHz, recovery: true}
              - delete: {node: s.oled}
              - replace:
                  node: s.adc
                  with: {compatible: microchip/mcp3426, bus: $bus @ 0x6a}
              - set: {node: s.adc, when: board_rev >= b}
            """)
        description = resolve(directory / "app.io.yaml", {"board_rev": "b"})
        i2c1 = description.nodes["i2c1"]
        self.assertEqual(values(i2c1)["rate"], "400 kHz")
        self.assertEqual(len(i2c1.entries["rate"].overlays), 1)
        self.assertEqual(i2c1.entries["rate"].defined.file,
                         "build/io_check_resolve/overlays/board.io.yaml")
        self.assertEqual(i2c1.entries["recovery"].overlays[0].line,
                         i2c1.entries["recovery"].defined.line)
        self.assertNotIn("s.oled", description.nodes)
        self.assertEqual(description.removed["s.oled"].reason, "deleted by overlay")
        self.assertEqual(description.nodes["s.adc"].compatible, "microchip/mcp3426")
        self.assertEqual(values(description.nodes["s.adc"])["bus"], "$bus @ 0x6a")
        self.assertEqual(len(description.nodes["s.adc"].entries["bus"].overlays), 1)

    def test_errors(self):
        app = "schema: tasuki-io/1\ninclude: [board.io.yaml]\n"
        cases = {
            "missing schema": ({"app.io.yaml": "devices: {}\n"}, "starts with 'schema"),
            "include missing": ({"app.io.yaml": "schema: tasuki-io/1\ninclude: [x.io.yaml]\n"},
                                "included file not found"),
            "cycle": ({"app.io.yaml": "schema: tasuki-io/1\ninclude: [b.io.yaml]\n",
                       "b.io.yaml": "schema: tasuki-io/1\ninclude: [app.io.yaml]\n"},
                      "include cycle"),
            "duplicate node": ({"app.io.yaml": app + "devices:\n  mcu: {compatible: a/b}\n"},
                               "duplicate node 'mcu'"),
            "bad label": ({"app.io.yaml": "schema: tasuki-io/1\ndevices:\n  Mcu: {compatible: a/b}\n"},
                          "invalid label 'Mcu'"),
            "no compatible": ({"app.io.yaml": "schema: tasuki-io/1\ndevices:\n  m: {x: 1}\n"},
                              "has no compatible"),
            "groups not yet": ({"app.io.yaml": "schema: tasuki-io/1\ngroups: {}\n"},
                               "not implemented yet"),
            "duplicate signal": ({"app.io.yaml": app + "signals:\n  s: {from: mcu.PA0}\n",
                                  "board.io.yaml": "schema: tasuki-io/1\n"
                                  "signals:\n  s: {from: mcu.PA1}\n"},
                                 "duplicate signal 's'"),
            "bad signal name": ({"app.io.yaml": "schema: tasuki-io/1\nsignals:\n  S: {from: x}\n"},
                                "invalid signal name 'S'"),
            "unknown overlay node": ({"app.io.yaml": app + "overlays:\n  - set: {node: nope, x: 1}\n"},
                                     "unknown node 'nope'"),
            "two operations": ({"app.io.yaml": app + "overlays:\n  - {set: {node: mcu}, delete: {node: mcu}}\n"},
                               "exactly one operation"),
            "set compatible": ({"app.io.yaml": app + "overlays:\n  - set: {node: mcu, compatible: a/b}\n"},
                               "use a replace overlay"),
            "delete twice": ({"app.io.yaml": app + "overlays:\n  - delete: {node: mcu}\n"
                              "  - delete: {node: mcu}\n"}, "already deleted"),
            "unknown variable": ({"app.io.yaml": app + "devices:\n  x: {compatible: a/b, when: rev == a}\n"},
                                 "unknown variable 'rev'"),
            "bad variable value": ({"app.io.yaml": app + "devices:\n  x: {compatible: a/b, when: board_rev == z}\n"},
                                   "'z' is not a value of 'board_rev'"),
            "unset build variable": ({"app.io.yaml": app + "devices:\n  x: {compatible: a/b, when: board_rev == a}\n"},
                                     "has no value"),
            "has on scalar": ({"app.io.yaml": app + "devices:\n  x: {compatible: a/b, when: board has a}\n"},
                              "applies to list variables"),
            "order on board": ({"app.io.yaml": app + "devices:\n  x: {compatible: a/b, when: board > a}\n"},
                               "no declared order"),
            "unknown param": ({"app.io.yaml": app + "instances:\n  s: {component: sensors.io.yaml, bus: i2c1, spi: x}\n"},
                              "no parameter 'spi'"),
            "missing param": ({"app.io.yaml": app + "instances:\n  s: {component: sensors.io.yaml}\n"},
                              "missing parameter 'bus'"),
            "component overlays": ({"app.io.yaml": app + "instances:\n  s: {component: c.io.yaml}\n",
                                    "c.io.yaml": "component: c\noverlays: []\n"},
                                   "components cannot contain overlays"),
            "duplicate variable": ({"app.io.yaml": app + "variables:\n  zone: {kind: build, values: [x]}\n"},
                                   "already declared"),
        }
        for name, (contents, message) in cases.items():
            with self.subTest(name):
                defaults = {"board.io.yaml": BOARD, "sensors.io.yaml": SENSORS}
                defaults.update(contents)
                directory = WORK / "errors"
                shutil.rmtree(directory, ignore_errors=True)
                directory.mkdir(parents=True)
                for file_name, text in defaults.items():
                    (directory / file_name).write_text(textwrap.dedent(text).lstrip("\n"))
                assignment = {} if name == "unset build variable" else {"board_rev": "a"}
                with self.assertRaises(IoError) as raised:
                    resolve(directory / "app.io.yaml", assignment)
                diagnostic = raised.exception.diagnostics[0]
                self.assertIn(message, diagnostic.message)

    def test_cycle_notes_show_the_chain(self):
        directory = files("cycle", a_dot_io_dot_yaml="schema: tasuki-io/1\ninclude: [b.io.yaml]\n",
                          b_dot_io_dot_yaml="schema: tasuki-io/1\ninclude: [a.io.yaml]\n")
        with self.assertRaises(IoError) as raised:
            resolve(directory / "a.io.yaml")
        text = str(raised.exception)
        self.assertIn("include cycle through build/io_check_resolve/cycle/a.io.yaml", text)
        self.assertIn("note: includes build/io_check_resolve/cycle/b.io.yaml", text)

    def test_set_errors(self):
        directory = files("set", app_dot_io_dot_yaml="""
            schema: tasuki-io/1
            variables:
              rev: {kind: runtime, values: [a]}
            devices: {}
            """)
        cases = [({"nope": "x"}, "unknown variable"), ({"rev": "a"}, "runtime variable"),
                 ({"features": "x"}, "expects a list")]
        for assignment, message in cases:
            with self.subTest(message):
                with self.assertRaises(IoError) as raised:
                    resolve(directory / "app.io.yaml", assignment)
                self.assertIn(message, str(raised.exception))
        self.assertEqual(parse_assignments(["board=nucleo-h563zi", "features=uart,usb"]),
                         {"board": "nucleo-h563zi", "features": ["uart", "usb"]})
        self.assertEqual(parse_assignments(["features=uart"]), {"features": ["uart"]})


class Predicates(unittest.TestCase):
    VARIABLES = dict(pred.BUILTIN_VARIABLES, rev=pred.Variable("rev", "build", ("a", "b", "c")),
                     zone=pred.Variable("zone", "runtime", ("north", "south")))

    def parse(self, text):
        return pred.parse(text, Location("p", 1, 1), self.VARIABLES)

    def test_simplification(self):
        assignment = {"rev": "b", "features": ["net"], "board": "nucleo-h563zi"}
        cases = {
            "rev >= b": True, "rev < b": False, "features has net": True,
            "not features has usb": True, "board == nucleo-h563zi and rev > a": True,
            "rev == a or zone == north": "zone == north",
            "rev == b and (zone == north or zone == south)": "zone == north or zone == south",
            "not (zone == north)": "not zone == north", "true": True, "false or false": False,
        }
        for text, expected in cases.items():
            with self.subTest(text):
                result = pred.partial(self.parse(text), assignment, self.VARIABLES)
                self.assertEqual(result if isinstance(result, bool) else str(result), expected)

    def test_errors_with_columns(self):
        cases = {"rev ==": "ends too early", "rev = a": "unexpected character '='",
                 "(rev == a": "expected ')'", "rev == a b": "unexpected 'b'",
                 "rev == and": "expected a value", "rev is a": "expected a comparison"}
        for text, message in cases.items():
            with self.subTest(text):
                with self.assertRaises(IoError) as raised:
                    self.parse(text)
                self.assertIn(message, raised.exception.diagnostics[0].message)


if __name__ == "__main__":
    unittest.main()
