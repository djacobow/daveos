"""The Python remote-bus reference codec (tools/daveos_io/remote.py)."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from daveos_io import remote  # noqa: E402


class Codec(unittest.TestCase):
    def test_vectors_file_matches_the_reference(self):
        # tests/io_remote/remote.cpp checks the C++ codec against the same file.
        text = (ROOT / "tests/io_remote/vectors.txt").read_text()
        self.assertEqual(text, remote.vectors_text())

    def test_round_trip_and_errors(self):
        for name, data in remote.vectors():
            with self.subTest(name):
                self.assertEqual(remote.encode(remote.decode(data)), data)
        data = dict(remote.vectors())["xfer"]
        cases = {
            "truncated": data[:10],
            "bad_crc": data[:14] + bytes([data[14] ^ 1]) + data[15:],
            "bad_version": remote.encode(remote.Frame(0, 1, b"", version=2)),
            "unsupported": remote.encode(remote.Frame(0, 1, b"", flags=1)),
        }
        for error, frame in cases.items():
            with self.subTest(error):
                with self.assertRaises(remote.ProtocolError) as raised:
                    remote.decode(frame)
                self.assertEqual(str(raised.exception), error)

    def test_payloads(self):
        self.assertEqual(remote.xfer_request(0x68, [("write", b"\x88"), ("read", 3)]),
                         bytes([0x68, 2, 0, 1, 0, 0x88, 1, 3, 0]))
        self.assertEqual(remote.status_name(8), "nack")
        self.assertEqual(remote.status_name(15), "uncertain")
        self.assertEqual(remote.status_name(0x81), "unknown_port")
        describe = (bytes([0]) + remote.text("h563") + bytes([2])
                    + bytes([1, 0, 0]) + remote.text("i2c") + bytes.fromhex("80380100")
                    + bytes([0, 4, 0, 4]) + bytes([2, 0, 1]) + remote.text("gpio") + bytes([4, 3]))
        parsed = remote.parse_describe(describe)
        self.assertEqual(parsed.name, "h563")
        self.assertEqual([(p.number, p.interface, p.rate, p.lines) for p in parsed.ports],
                         [(1, "i2c", 80000, 0), (2, "gpio", 0, 4)])


if __name__ == "__main__":
    unittest.main()
