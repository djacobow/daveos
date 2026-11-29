"""MCU-pin io::gpio::Line loopback: PA8 and PE11 joined through a resistor.

Fixture (docs/design/io.md): the pair was verified by register pokes before
these tests. Only one line drives at a time; the resistor limits current.
"""
import re

import pytest

import build_config

pytestmark = pytest.mark.hil


def test_line_loopback(hil_config, request):
    build_config.require_fixture(hil_config['build'], 'line-loopback', reason='PA8-PE11 resistor')
    board = request.getfixturevalue('board')
    board.query(board.uart, 'io tree', r'#\d+ id 8 wire0 tasuki/line-loopback ready')
    board.query(board.uart, 'wire read', r'wire a=high b=high')  # pulled-up inputs
    for _ in range(10):
        board.query(board.uart, 'wire loopback', re.escape('> wire loopback'))
        match = board.uart.watch_for(r'wire loopback: (pass|fail.*)', timeout=5)
        assert match[1] == 'pass', match[0]
    board.query(board.uart, 'wire read', r'wire a=high b=high')
    board.query(board.uart, 'health status', 'Watchdog running')
    board.query(board.uart, 'health fault', 'No retained failure')
