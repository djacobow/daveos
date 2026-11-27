"""Signals on the H755: button and LEDs."""
import pytest

import signal_cases

pytestmark = pytest.mark.hil


def test_button_and_leds(board):
    signal_cases.check_button(board)
    signal_cases.check_leds(board)
    board.query(board.uart, 'health fault', 'No retained failure')
