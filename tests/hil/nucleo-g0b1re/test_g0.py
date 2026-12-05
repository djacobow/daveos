"""NUCLEO-G0B1RE: the UART console (tests/hil/small_cases.py).

The G0 port has no health module, USB or I2C yet (STM32-003-14), so the
health, burst-over-USB and display cases do not apply.
"""
import pytest

import small_cases

pytestmark = pytest.mark.hil


def test_commands(board):
    small_cases.check_commands(board)


def test_signals(board):
    small_cases.check_signals(board, button_kind='boolean', released='false')


def test_burst(board):
    small_cases.check_uart_burst(board)


def test_reset_and_reconnect(board):
    small_cases.check_reset_and_reconnect(board)
