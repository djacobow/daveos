"""Signals on the H563: button, LEDs and the MCP3425 as probe_V.

probe_V replaced `adc sample` after both agreed on a steady input (phase 4:
medians 1.630500 V each over ten reads).
"""
import pytest

import build_config
import signal_cases

pytestmark = pytest.mark.hil


def test_button_and_leds(board):
    signal_cases.check_button(board)
    signal_cases.check_leds(board)
    board.query(board.uart, 'health fault', 'No retained failure')


def test_probe_volts(hil_config, request):
    build_config.require_fixture(hil_config['build'], 'mcp3425', reason='MCP3425 on PB8/PB9')
    board = request.getfixturevalue('board')
    board.query(board.uart, 'io signals', r'probe_V id 5 in quantity ')
    for _ in range(5):
        volts = signal_cases.fresh_probe(board)
        assert -2.048 <= volts < 2.048, volts
