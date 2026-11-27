"""NCA9555 on I2C4 (PF14 SCL / PF15 SDA, 0x20): presence, P1.0<->P1.3 loopback.

Fixture (docs/design/io.md): A2..A0 low, P1.0 and P1.3 joined through 500
ohm (measured; first reported as P1.2), INT unwired. Lines 8 and 11 are P1.0
and P1.3. The loopback only drives
one of the two joined lines at a time, so the resistor limits any current.
"""
import re
import time

import pytest

import build_config

pytestmark = pytest.mark.hil


def test_expander_loopback(hil_config, request):
    build_config.require_fixture(hil_config['build'], 'nca9555', reason='NCA9555 on I2C4 PF14/PF15')
    board = request.getfixturevalue('board')

    board.query(board.uart, 'io scan i2c4', r'I2C4 ACK map', timeout=10)
    board.uart.watch_for(r'20 \*', timeout=5)
    board.uart.watch_for(r'I2C scan complete', timeout=5)
    board.query(board.uart, 'io tree', r'#\d+ id 7 exp0 nxp/nca9555 ready')
    board.query(board.uart, 'exp status', r'expander ready, generation 0')

    for _ in range(5):
        board.query(board.uart, 'exp loopback 8 11', re.escape('> exp loopback 8 11'))
        match = board.uart.watch_for(r'exp loopback 8<->11: (pass|fail)', timeout=5)
        assert match[1] == 'pass'

    # Both lines are back to inputs, pulled high by the expander. The release
    # is a request the expander flushes within a few ms; status shows
    # confirmed state, so let it settle.
    time.sleep(0.1)
    board.query(board.uart, 'exp status', r'P1\.7-0 direction iiiiiiii level 11111111')
    board.query(board.uart, 'exp read 11', r'P1\.3 high, \d+ us old \(last attempt ok\)')

    # Single steps by hand, then back to input.
    board.query(board.uart, 'exp dir 8 output low', re.escape('> exp dir 8 output low'))
    board.query(board.uart, 'exp read 11', r'P1\.3 (high|low)')  # settles within 20 ms
    match = board.query(board.uart, 'exp read 11', r'P1\.3 (high|low)', timeout=5)
    for _ in range(10):
        if match[1] == 'low':
            break
        match = board.query(board.uart, 'exp read 11', r'P1\.3 (high|low)')
    assert match[1] == 'low'
    board.query(board.uart, 'exp dir 8 input', re.escape('> exp dir 8 input'))

    # No expander transfer has failed.
    stats = board.query(board.uart, 'io stats',
                        r'exp0: reads=\d+ writes=\d+ completed=(\d+) failed=(\d+) timeouts=(\d+)')
    assert int(stats[1]) > 0
    assert (int(stats[2]), int(stats[3])) == (0, 0)
    board.query(board.uart, 'health status', 'Watchdog running')
    board.query(board.uart, 'health fault', 'No retained failure')
