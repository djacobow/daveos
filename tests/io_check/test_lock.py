"""io.lock stable identities (check 12)."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from tasuki_io import lock as io_lock  # noqa: E402
from tasuki_io.diagnostics import IoError  # noqa: E402
from model_cases import WORK, model  # noqa: E402

APP = """
    devices:
      adc0: {compatible: microchip/mcp3425, bus: i2c1 @ 0x68}
    """


class Lock(unittest.TestCase):
    def setUp(self):
        self.path = WORK / "io.lock"

    def write(self, text):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(text, encoding="utf-8")

    def test_update_assigns_in_init_declaration_order_and_round_trips(self):
        result = model(APP)
        updated, changed = io_lock.check(result, io_lock.Lock(), "io.lock", update=True)
        self.assertTrue(changed)
        # spi1 is optional and unused here, so it is pruned and takes no ID.
        self.assertEqual(updated.nodes, {"mcu": 1, "i2c1": 2, "adc0": 3})
        self.write(updated.text())
        again = io_lock.load(self.path)
        self.assertEqual(again.nodes, updated.nodes)
        same, changed = io_lock.check(model(APP), again, "io.lock", update=False)
        self.assertFalse(changed)

    def test_new_node_needs_update(self):
        lock = io_lock.Lock({"mcu": 1, "i2c1": 2, "spi1": 3})
        with self.assertRaises(IoError) as raised:
            io_lock.check(model(APP), lock, "io.lock", update=False)
        self.assertIn("node 'adc0' (new) has no ID in io.lock; run with --update-lock",
                      str(raised.exception))

    def test_ids_never_reused_and_absent_entries_kept(self):
        lock = io_lock.Lock({"mcu": 1, "i2c1": 2, "spi1": 3, "oled": 4}, retired=[9])
        updated, _ = io_lock.check(model(APP), lock, "io.lock", update=True)
        self.assertEqual(updated.nodes["adc0"], 10)
        self.assertEqual(updated.nodes["oled"], 4)  # absent from this build, kept

    def test_rename_keeps_id(self):
        lock = io_lock.Lock({"mcu": 1, "i2c1": 2, "spi1": 3, "adc": 4})
        app = APP.replace("bus: i2c1 @ 0x68}", "bus: i2c1 @ 0x68, renamed_from: adc}")
        with self.assertRaises(IoError) as raised:
            io_lock.check(model(app), lock, "io.lock", update=False)
        self.assertIn("(renamed from 'adc')", str(raised.exception))
        updated, _ = io_lock.check(model(app), lock, "io.lock", update=True)
        self.assertEqual(updated.nodes["adc0"], 4)
        self.assertNotIn("adc", updated.nodes)
        bad = APP.replace("bus: i2c1 @ 0x68}", "bus: i2c1 @ 0x68, renamed_from: nope}")
        with self.assertRaises(IoError) as raised:
            io_lock.check(model(bad), lock, "io.lock", update=True)
        self.assertIn("renamed_from 'nope' is not in io.lock", str(raised.exception))

    def test_bad_lock_files(self):
        cases = {
            "format": ("nodes: {}\n", "starts with 'lock:"),
            "duplicate id": ("lock: tasuki-io-lock/1\nnodes: {a: 1, b: 1}\n", "assigned twice"),
            "retired in use": ("lock: tasuki-io-lock/1\nnodes: {a: 1}\nretired: {nodes: [1]}\n",
                               "still assigned"),
            "bad id": ("lock: tasuki-io-lock/1\nnodes: {a: 0}\n", "integer from 1"),
            "unknown key": ("lock: tasuki-io-lock/1\nids: {}\n", "unknown key 'ids'"),
        }
        for name, (text, message) in cases.items():
            with self.subTest(name):
                self.write(text)
                with self.assertRaises(IoError) as raised:
                    io_lock.load(self.path)
                self.assertIn(message, str(raised.exception))

    def test_missing_lock_is_empty(self):
        self.assertEqual(io_lock.load(WORK / "absent.lock").nodes, {})


if __name__ == "__main__":
    unittest.main()
