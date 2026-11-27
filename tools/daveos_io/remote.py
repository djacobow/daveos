"""Python reference for the DaveOS remote-bus protocol (lib/io/remote/protocol.hpp).

Version-1 frames, little-endian:

    version u8 | kind u8 | flags u8 | session u16 | seq u16 | port u16 |
    op u8 | len u16 | payload | trailer_len u8 | trailer | crc32 u32

`encode`/`decode` match the C++ codec byte for byte; tests/io_remote/
vectors.txt holds frames both must agree on. `Client` is a small host-side
client over a UDP socket, for HIL tests and tools: discover a server by name,
describe it, run I2C transfers and GPIO operations.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import binascii
import socket
import struct
import time

VERSION = 1
SERVER_PORT = 5701
KINDS = {"request": 0, "reply": 1, "discover": 2, "announce": 3}
OPS = {"describe": 0, "xfer": 1, "probe": 2, "reset": 3, "gpio_write": 4, "gpio_read": 5,
       "gpio_direction": 6}
# hal::Status values (lib/hal/status.h) and protocol errors.
STATUS = ["ok", "busy", "invalid_argument", "unsupported_buffer", "not_initialized",
          "initialization_failed", "timeout", "timer_error", "nack", "arbitration_lost",
          "hardware_error", "response_mismatch", "faulted", "aborted", "unavailable",
          "uncertain"]
REPLY_ERRORS = {0x80: "unsupported", 0x81: "unknown_port", 0x82: "bad_request"}
_HEADER = struct.Struct("<BBBHHHBH")


class ProtocolError(ValueError):
    pass


@dataclass
class Frame:
    kind: int
    op: int
    payload: bytes = b""
    session: int = 0
    seq: int = 0
    port: int = 0
    flags: int = 0
    trailer: bytes = b""
    version: int = VERSION


def encode(frame: Frame) -> bytes:
    body = _HEADER.pack(frame.version, frame.kind, frame.flags, frame.session, frame.seq,
                        frame.port, frame.op, len(frame.payload)) + frame.payload
    body += bytes([len(frame.trailer)]) + frame.trailer
    return body + struct.pack("<I", binascii.crc32(body))


def decode(data: bytes) -> Frame:
    """A frame, or ProtocolError naming the C++ DecodeError equivalent."""
    if len(data) < _HEADER.size + 5:
        raise ProtocolError("truncated")
    version, kind, flags, session, seq, port, op, length = _HEADER.unpack_from(data)
    end = _HEADER.size + length
    if end + 1 > len(data) - 4:
        raise ProtocolError("truncated")
    trailer_length = data[end]
    if end + 1 + trailer_length != len(data) - 4:
        raise ProtocolError("truncated")
    if struct.unpack_from("<I", data, len(data) - 4)[0] != binascii.crc32(data[:-4]):
        raise ProtocolError("bad_crc")
    if version != VERSION:
        raise ProtocolError("bad_version")
    frame = Frame(kind, op, data[_HEADER.size:end], session, seq, port, flags,
                  data[end + 1:end + 1 + trailer_length], version)
    if flags or trailer_length:
        raise ProtocolError("unsupported")
    return frame


def text(value: str) -> bytes:
    raw = value.encode()
    return bytes([len(raw)]) + raw


# ----- payloads ----------------------------------------------------------------
def xfer_request(address: int, actions: list[tuple[str, int | bytes]]) -> bytes:
    """actions: ("write", b"...") or ("read", length)."""
    out = bytes([address, len(actions)])
    for kind, value in actions:
        if kind == "write":
            out += struct.pack("<BH", 0, len(value)) + value
        else:
            out += struct.pack("<BH", 1, value)
    return out


def status_name(code: int) -> str:
    if code < len(STATUS):
        return STATUS[code]
    return REPLY_ERRORS.get(code, f"0x{code:02x}")


@dataclass
class Port:
    number: int
    interface: str
    name: str
    rate: int = 0
    max_write: int = 0
    max_read: int = 0
    lines: int = 0


@dataclass
class Description:
    name: str
    ports: list[Port] = field(default_factory=list)


def parse_describe(payload: bytes) -> Description:
    offset = 1
    length = payload[offset]
    name = payload[offset + 1:offset + 1 + length].decode()
    offset += 1 + length
    count = payload[offset]
    offset += 1
    result = Description(name)
    for _ in range(count):
        number, interface = struct.unpack_from("<HB", payload, offset)
        offset += 3
        length = payload[offset]
        port_name = payload[offset + 1:offset + 1 + length].decode()
        offset += 1 + length
        if interface == 0:
            rate, max_write, max_read = struct.unpack_from("<IHH", payload, offset)
            offset += 8
            result.ports.append(Port(number, "i2c", port_name, rate, max_write, max_read))
        else:
            lines = payload[offset]
            offset += 2
            result.ports.append(Port(number, "gpio", port_name, lines=lines))
    return result


# ----- golden vectors ------------------------------------------------------------
def vectors() -> list[tuple[str, bytes]]:
    """Frames the C++ and Python codecs must agree on (tests/io_remote/vectors.txt)."""
    return [
        ("discover", encode(Frame(KINDS["discover"], 0, text("h563")))),
        ("announce", encode(Frame(KINDS["announce"], 0, text("h563"), session=0x1234))),
        ("describe", encode(Frame(KINDS["request"], OPS["describe"], seq=1))),
        ("xfer", encode(Frame(KINDS["request"], OPS["xfer"],
                              xfer_request(0x68, [("write", b"\x88"), ("read", 3)]),
                              session=0x1234, seq=2, port=1))),
        ("xfer_reply", encode(Frame(KINDS["reply"], OPS["xfer"], bytes([0, 2]) + b"\x65\xe8\x08",
                                    session=0x1234, seq=2, port=1))),
        ("gpio_write", encode(Frame(KINDS["request"], OPS["gpio_write"], bytes([2, 1]),
                                    session=0x1234, seq=3, port=2))),
        ("nack_reply", encode(Frame(KINDS["reply"], OPS["probe"], bytes([8]), session=7, seq=9,
                                    port=1))),
    ]


def vectors_text() -> str:
    lines = ["# DaveOS remote-bus golden frames: name hex. Generated by",
             "# tools/daveos_io/remote.py vectors(); tests/io_remote checks both codecs."]
    lines += [f"{name} {data.hex()}" for name, data in vectors()]
    return "\n".join(lines) + "\n"


# ----- host client ---------------------------------------------------------------
class Client:
    """A blocking host client: one request at a time, retransmitting on loss."""

    def __init__(self, server: tuple[str, int] | None = None, name: str | None = None,
                 timeout: float = 0.5, retries: int = 4, bind: str = ""):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        self.sock.bind((bind, 0))
        self.timeout, self.retries = timeout, retries
        self.server = server or self.discover(name)
        self.session = None
        self.seq = 0

    def close(self):
        self.sock.close()

    def discover(self, name: str, address: str = "255.255.255.255") -> tuple[str, int]:
        request = encode(Frame(KINDS["discover"], 0, text(name)))
        for _ in range(self.retries * 2):
            self.sock.sendto(request, (address, SERVER_PORT))
            deadline = time.monotonic() + self.timeout
            while time.monotonic() < deadline:
                self.sock.settimeout(max(0.01, deadline - time.monotonic()))
                try:
                    data, sender = self.sock.recvfrom(2048)
                except socket.timeout:
                    break
                frame = decode(data)
                if frame.kind == KINDS["announce"] and frame.payload[1:].decode() == name:
                    return sender
        raise TimeoutError(f"no announce from {name}")

    def request(self, op: str, payload: bytes = b"", port: int = 0) -> tuple[str, bytes]:
        self.seq = (self.seq + 1) & 0xFFFF
        frame = Frame(KINDS["request"], OPS[op], payload, self.session or 0, self.seq, port)
        data = encode(frame)
        for _ in range(self.retries):
            self.sock.sendto(data, self.server)
            deadline = time.monotonic() + self.timeout
            while time.monotonic() < deadline:
                self.sock.settimeout(max(0.01, deadline - time.monotonic()))
                try:
                    raw, _ = self.sock.recvfrom(2048)
                except socket.timeout:
                    break
                reply = decode(raw)
                if reply.kind == KINDS["reply"] and reply.seq == self.seq:
                    self.session = reply.session
                    return status_name(reply.payload[0]), reply.payload[1:]
        raise TimeoutError(f"no reply to {op}")

    def describe(self) -> Description:
        status, rest = self.request("describe")
        if status != "ok":
            raise ProtocolError(status)
        return parse_describe(bytes([0]) + rest)

    def xfer(self, port: int, address: int, actions) -> tuple[str, bytes]:
        status, rest = self.request("xfer", xfer_request(address, actions), port)
        return status, rest[1:] if rest else b""

    def gpio_write(self, port: int, line: int, level: int) -> str:
        return self.request("gpio_write", bytes([line, level]), port)[0]

    def gpio_direction(self, port: int, line: int, output: bool, level: int = 0) -> str:
        return self.request("gpio_direction", bytes([line, 1 if output else 0, level]), port)[0]

    def gpio_read(self, port: int, line: int) -> tuple[str, int | None]:
        status, rest = self.request("gpio_read", bytes([line]), port)
        return status, (rest[0] if status == "ok" else None)


if __name__ == "__main__":  # pragma: no cover
    print(vectors_text(), end="")
