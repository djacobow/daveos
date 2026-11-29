"""Real console descriptions and the io_check.py command line."""
import contextlib
import io
from pathlib import Path
import re
import shutil
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from tasuki_io.bindings import discover, load_interfaces, repository_dirs  # noqa: E402
from tasuki_io.cli import main  # noqa: E402
from tasuki_io.diagnostics import IoError  # noqa: E402
from tasuki_io.elaborated import loads  # noqa: E402
from tasuki_io.model import build  # noqa: E402
from tasuki_io.resolve import resolve  # noqa: E402
from tasuki_io.units import format_quantity  # noqa: E402

WORK = ROOT / "build" / "io_check_cli"
APP = ROOT / "examples/stm32_console/app.io.yaml"
LOCK = ROOT / "examples/stm32_console/io.lock"
CHIPS = {"nucleo-h563zi": "stm32h5", "nucleo-h755zi-q": "stm32h7"}
# Each board's test bench IO (targets/fixtures): the H563's MCP3425 and SD
# reader; the H755's NCA9555, loopback wire, SSD1306 and SD reader.
BENCH = {"nucleo-h563zi": ROOT / "targets/fixtures/bench-h563.io.yaml",
         "nucleo-h755zi-q": ROOT / "targets/fixtures/bench-h755.io.yaml",
         "nucleo-h503rb": ROOT / "targets/fixtures/bench-h503.io.yaml"}
BENCH_NODES = {"nucleo-h563zi": {"adc0", "sd0"},
               "nucleo-h755zi-q": {"exp0", "wire0", "oled", "sd0"}}


def bindings_for(board):
    return repository_dirs(CHIPS[board])


def board_io(board):
    """The board's own description, which Tasuki adds to an app's
    (docs/spec/apps.md); the console example no longer includes it."""
    return ROOT / "platform/stm32/boards" / board / "board.io.yaml"


def resolve_app(assignment, extra=()):
    return resolve(APP, assignment, [board_io(assignment["board"])] + list(extra))


def with_device(text, line):
    """The description with one more device, placed first under devices:."""
    assert "\ndevices:\n" in text
    return text.replace("\ndevices:\n", f"\ndevices:\n  {line}\n", 1)


def run(*args):
    # As Tasuki's app build does: a check that names a board includes the
    # board's description first.
    args = list(args)
    boards = [str(arg).split("=", 1)[1] for arg in args if str(arg).startswith("board=")]
    if args[:1] == ["check"] and boards:
        args[2:2] = ["--include", board_io(boards[0])]
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = main([str(arg) for arg in args])
    return code, stdout.getvalue(), stderr.getvalue()


class ConsoleDescriptions(unittest.TestCase):
    def test_both_boards_with_and_without_bench(self):
        """Bench devices come only from the fixture; console ports follow
        their features (the example's overlays)."""
        interfaces = load_interfaces()
        for board in CHIPS:
            found = discover(bindings_for(board), interfaces)
            for bench in (False, True):
                for features in ([], ["uart"]):
                    with self.subTest(board=board, bench=bench, features=features):
                        model = build(resolve_app({"board": board, "features": features},
                                              [BENCH[board]] if bench else []),
                                      found, interfaces)
                        for node in BENCH_NODES[board]:
                            self.assertEqual(node in model.devices, bench)
                        connected = {port for port, c in model.devices["console"].connections.items()
                                     if c.provider is not None}
                        self.assertEqual(connected, {"port0"} if features else set())

    def test_generated_header(self):
        """io.hpp gives I2C1 and SPI1 the described tables and each module
        its index: the H755 bench's display on I2C1, its SD card on SPI1."""
        output = WORK / "io_nucleo-h755zi-q.hpp"
        WORK.mkdir(parents=True, exist_ok=True)
        code, _, stderr = run("check", APP, "--bindings", *bindings_for("nucleo-h755zi-q"),
                              "--set", "board=nucleo-h755zi-q", "--set", "features=ssd1306",
                              "--include", BENCH["nucleo-h755zi-q"], "--lock", LOCK,
                              "--cpp", output)
        self.assertEqual(code, 0, stderr)
        text = output.read_text()
        self.assertIn("board::io::I2C1Traits, 80000, 1>;", text)
        self.assertIn("I2c1 i2c1{platform, {{{0x3c}}}};", text)
        self.assertIn("inline constexpr std::size_t kOledBus = 0;", text)
        self.assertIn("inline constexpr std::size_t kSd0Bus = 0;", text)
        self.assertIn('#include "platform/stm32/boards/i2c1.hpp"', text)
        self.assertIn("//   targets/fixtures/bench-h755.io.yaml", text)

    def test_i2c1_only_with_an_i2c_feature(self):
        interfaces = load_interfaces()
        model = build(resolve_app({"board": "nucleo-h563zi", "features": ["uart"]}),
                      discover(bindings_for("nucleo-h563zi"), interfaces), interfaces)
        self.assertNotIn("i2c1", model.devices)
        self.assertEqual(model.description.removed["i2c1"].reason, "optional and unused")

    def test_h755_expander_on_i2c4(self):
        interfaces = load_interfaces()
        model = build(resolve_app({"board": "nucleo-h755zi-q", "features": []},
                              [BENCH["nucleo-h755zi-q"]]),
                      discover(bindings_for("nucleo-h755zi-q"), interfaces), interfaces)
        self.assertEqual(model.order, ["mcu", "i2c1", "spi1", "i2c4", "exp0", "wire0", "oled",
                                       "sd0", "console"])
        self.assertEqual(model.devices["exp0"].connections["bus"].attachment, {"address": 0x20})

    def test_h503_usb_console_and_display(self):
        """NUCLEO-H503RB: SSD1306 on I2C1 PB6/PB7, USB as the only console port."""
        interfaces = load_interfaces()
        model = build(resolve_app({"board": "nucleo-h503rb", "features": ["usb", "ssd1306"]},
                                  [BENCH["nucleo-h503rb"]]),
                      discover(repository_dirs("stm32h5"), interfaces), interfaces)
        self.assertEqual(model.order, ["mcu", "i2c1", "usb", "oled", "console"])
        self.assertEqual(model.devices["mcu"].binding.compatible, "st/stm32h503rb")
        pins = {claim.key[-1] for claim in model.devices["i2c1"].claims if claim.kind == "pin"}
        self.assertEqual(pins, {"PB6", "PB7"})
        connected = {port for port, c in model.devices["console"].connections.items()
                     if c.provider is not None}
        self.assertEqual(connected, {"port1"})
        tx = model.devices["usb"].capabilities["stream"]["tx_buffer"]
        self.assertEqual(format_quantity(tx), "1 KiB")
        WORK.mkdir(parents=True, exist_ok=True)
        output = WORK / "io_h503.hpp"
        code, _, stderr = run("check", APP, "--bindings", *repository_dirs("stm32h5"),
                              "--set", "board=nucleo-h503rb", "--set", "features=usb,ssd1306",
                              "--lock", LOCK, "--cpp", output)
        self.assertEqual(code, 0, stderr)
        self.assertIn("UsbStreamFor<1024>", output.read_text())

    def test_console_transports_claim_their_pins(self):
        """vcp (the ST-LINK UART) and usb are stream providers present with their features."""
        interfaces = load_interfaces()
        claims = {"nucleo-h563zi": {"PD8", "PD9", "PA11", "PA12"},
                  "nucleo-h755zi-q": {"PD8", "PD9", "PA11", "PA12", "PA9"}}
        for board in CHIPS:
            found = discover(bindings_for(board), interfaces)
            with self.subTest(board):
                model = build(resolve_app({"board": board, "features": ["uart", "usb"]}),
                              found, interfaces)
                self.assertEqual(model.order, ["mcu", "vcp", "usb", "console"])
                pins = {claim.key[-1] for path in ("vcp", "usb")
                        for claim in model.devices[path].claims if claim.kind == "pin"}
                self.assertEqual(pins, claims[board])
                self.assertEqual(format_quantity(model.devices["vcp"].properties["baud"]),
                                 "1 MHz")
                model = build(resolve_app({"board": board, "features": []}), found, interfaces)
                self.assertNotIn("vcp", model.devices)
                self.assertNotIn("usb", model.devices)

    def test_console_pins_are_not_free(self):
        WORK.mkdir(parents=True, exist_ok=True)
        description = WORK / "console_pins.io.yaml"  # two levels below the root, like APP
        description.write_text(with_device(
            APP.read_text(), "probe: {compatible: tasuki/line-loopback, a: mcu.PD8, b: mcu.PA12}"))
        interfaces = load_interfaces()
        with self.assertRaises(IoError) as raised:
            build(resolve(description, {"board": "nucleo-h563zi", "features": ["uart", "usb"]}),
                  discover(bindings_for("nucleo-h563zi"), interfaces), interfaces)
        problem = str(raised.exception)
        self.assertIn("vcp", problem)
        self.assertIn("usb", problem)

    def test_lock_covers_both_boards(self):
        for board in CHIPS:
            with self.subTest(board):
                code, _, stderr = run("check", APP, "--bindings", *bindings_for(board),
                                      "--set", f"board={board}", "--set", "features=ssd1306",
                                      "--include", BENCH[board], "--lock", LOCK)
                self.assertEqual(code, 0, stderr)


class CommandLine(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(WORK, ignore_errors=True)
        WORK.mkdir(parents=True)

    def outputs(self, description=APP, extra=()):
        return run("check", description, "--bindings", *bindings_for("nucleo-h563zi"),
                   "--set", "board=nucleo-h563zi", "--set", "features=",
                   "--include", BENCH["nucleo-h563zi"], "--lock", LOCK,
                   "--report", WORK / "io_report.txt", "--dot", WORK / "io.dot",
                   "--mermaid", WORK / "io.mmd", "--json", WORK / "io.json",
                   "--depfile", WORK / "io.d", *extra)

    def test_outputs_and_provenance(self):
        code, _, stderr = self.outputs()
        self.assertEqual(code, 0, stderr)
        report = (WORK / "io_report.txt").read_text()
        header = [line[4:] for line in report.splitlines() if line.startswith("#   ")]
        self.assertEqual(header, sorted(header))
        self.assertEqual(header, [
            "examples/stm32_console/app.io.yaml", "examples/stm32_console/io.lock",
            "lib/console/console.hpp", "lib/drivers/mcp3425.h", "lib/io/conversions.yaml", "lib/io/interfaces.yaml",
            "lib/io/units.yaml", "lib/storage/sd/card.hpp",
            "platform/stm32/boards/nucleo-h563zi/board.io.yaml", "platform/stm32/bus/driver.h",
            "targets/chips/stm32h563zi.yaml", "targets/fixtures/bench-h563.io.yaml"])
        self.assertIn("adc0.bus -> i2c1.i2c  [address=0x68]", report)
        self.assertIn("probe_V  id 5     adc0.ch.0  in, quantity, V, every 200 ms", report)
        self.assertIn("i2c1: 3.3% of bus time", report)
        model_json = loads((WORK / "io.json").read_text())
        self.assertEqual([s.path for s in model_json.signals],
                         ["button", "led1", "led2", "led3", "probe_V"])
        self.assertEqual(model_json.signal("led1").id, 2)
        self.assertIn("tcp1000: when: features has tcp is false", report)
        for name, prefix in (("io.dot", "//"), ("io.mmd", "%%")):
            self.assertTrue((WORK / name).read_text().startswith(
                f"{prefix} Generated by tools/tasuki_io (graph). Do not edit."))
        # The depfile lists a superset of the provenance inputs.
        depfile = (WORK / "io.d").read_text()
        self.assertTrue(depfile.startswith(f"{WORK / 'io_report.txt'}: "))
        for path in header:
            self.assertIn(str(ROOT / path), depfile)
        self.assertIn(str(ROOT / "lib/drivers/ssd1306.h"), depfile)  # scanned, not used
        self.assertIn(str(ROOT / "tools/tasuki_io/model.py"), depfile)

    def test_unchanged_outputs_are_not_rewritten(self):
        self.outputs()
        before = (WORK / "io_report.txt").stat().st_mtime_ns
        self.outputs()
        self.assertEqual((WORK / "io_report.txt").stat().st_mtime_ns, before)

    def test_bad_description_fails_without_outputs(self):
        text = with_device(APP.read_text(), "dup: {compatible: microchip/mcp3425, bus: i2c1 @ 0x68}")
        bad = WORK / "app.io.yaml"
        bad.write_text(text)  # build/io_check_cli is two levels below the root, like APP
        code, _, stderr = self.outputs(bad)
        self.assertEqual(code, 1)
        # The fixture's adc0 is attached first, so the application's dup collides.
        self.assertRegex(stderr, r"app\.io\.yaml:\d+:\d+: error: I2C address 0x68 on "
                         r"'i2c1\.i2c' overlaps 'adc0'")
        self.assertIn("bench-h563.io.yaml", stderr)
        self.assertIn("1 error", stderr)
        self.assertFalse((WORK / "io_report.txt").exists())

    def test_new_node_needs_lock_update(self):
        lock = WORK / "io.lock"
        shutil.copy(LOCK, lock)
        text = with_device(APP.read_text(), "extra: {compatible: microchip/mcp3425, bus: i2c1 @ 0x69}")
        description = WORK / "app.io.yaml"
        description.write_text(text)
        args = ("check", description, "--bindings", *bindings_for("nucleo-h563zi"), "--set", "board=nucleo-h563zi",
                "--set", "features=", "--include", BENCH["nucleo-h563zi"], "--lock", lock)
        code, _, stderr = run(*args)
        self.assertEqual(code, 1)
        self.assertIn("node 'extra' (new) has no ID", stderr)
        code, _, stderr = run(*args, "--update-lock")
        self.assertEqual(code, 0, stderr)
        ids = [int(n) for n in re.findall(r"^  \w+: (\d+)$", LOCK.read_text(), re.M)]
        self.assertIn(f"  extra: {max(ids) + 1}\n", lock.read_text())  # next unused ID

    def test_list_bindings(self):
        code, stdout, _ = run("list-bindings", "--bindings", *bindings_for("nucleo-h755zi-q"))
        self.assertEqual(code, 0)
        self.assertIn("microchip/mcp3425", stdout)
        # MCU bindings come from the chip descriptions, all in one directory.
        self.assertIn("st/stm32h755zi           targets/chips/stm32h755zi.yaml", stdout)
        self.assertIn("st/stm32h563zi", stdout)

    def test_missing_variable_in_include(self):
        WORK.mkdir(parents=True, exist_ok=True)
        description = WORK / "variable_include.io.yaml"
        description.write_text("schema: tasuki-io/1\n"
                               f"include: [{ROOT}/platform/stm32/boards/$board/board.io.yaml]\n")
        code, _, stderr = run("check", description, "--bindings", *bindings_for("nucleo-h563zi"))
        self.assertEqual(code, 1)
        self.assertIn("include path uses $board", stderr)


if __name__ == "__main__":
    unittest.main()
