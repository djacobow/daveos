"""Byte streams on the H563 (feature stream-bridge, docs/spec/io.md "Byte streams").

The console runs on USART3 and TCP 1000 at once; TCP 2000 is bridged to the
USB CDC port, which the host loops back with socat. Bytes sent to TCP 2000
return only after crossing the TCP and USB providers and the bridge twice.
"""
import os
import random
import re
import shutil
import socket
import subprocess
import time

import pytest

import build_config

pytestmark = pytest.mark.hil


@pytest.fixture
def bridged(hil_config, request):
    build_config.require(hil_config['build'], 'stream-bridge', reason='TCP 2000 bridged to USB')
    if not shutil.which('socat'):
        pytest.skip('socat is not installed')
    board = request.getfixturevalue('board')
    # The USB port is the bridge's now: echo everything it sends back to it.
    echo = subprocess.Popen(['socat', f'{hil_config["usb"]},raw,echo=0', 'PIPE'],
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        time.sleep(0.5)
        assert echo.poll() is None, echo.stderr.read()
        yield board
    finally:
        echo.terminate()
        echo.wait(5)


def receive(sock, size, timeout=10):
    data = bytearray()
    deadline = time.monotonic() + timeout
    while len(data) < size:
        sock.settimeout(max(0.05, deadline - time.monotonic()))
        try:
            chunk = sock.recv(size - len(data))
        except socket.timeout:
            break
        if not chunk:
            break
        data.extend(chunk)
    return bytes(data)


def test_tcp_bridge_loops_through_usb(bridged):
    board = bridged
    payload = bytes(random.Random(5).randrange(256) for _ in range(16384))
    with socket.create_connection((board.ip, 2000), timeout=5) as sock:
        start = time.monotonic()
        for offset in range(0, len(payload), 256):
            sock.sendall(payload[offset:offset + 256])
            time.sleep(0.002)  # stay within the board's buffers
        echoed = receive(sock, len(payload))
        elapsed = time.monotonic() - start
    print(f'{len(echoed)} of {len(payload)} bytes back in {elapsed:.2f} s')
    assert echoed == payload
    # The bridge port is not a console: no command ran from those bytes.
    board.query(board.uart, 'health fault', 'No retained failure')


def test_console_on_uart_and_tcp_at_once(bridged):
    board = bridged
    with socket.create_connection((board.ip, 1000), timeout=5) as sock:
        time.sleep(0.2)
        sock.sendall(b'board version\r\n')
        reply = b''
        deadline = time.monotonic() + 5
        while b'Application' not in reply and time.monotonic() < deadline:
            sock.settimeout(1)
            try:
                reply += sock.recv(4096)
            except socket.timeout:
                pass
        assert b'Application' in reply, reply
        # The same console: the TCP command is logged on the UART too, and a
        # UART command answers on TCP.
        board.uart.watch_for(re.escape('> board version'), timeout=5)
        board.query(board.uart, 'board button', 'BTN1: low')
        sock.settimeout(2)
        more = b''
        deadline = time.monotonic() + 3
        while b'BTN1: low' not in more and time.monotonic() < deadline:
            try:
                more += sock.recv(4096)
            except socket.timeout:
                pass
        assert b'BTN1: low' in more, more
    board.query(board.uart, 'board stats', r'console port1: rx \d+ tx \d+ bytes')
