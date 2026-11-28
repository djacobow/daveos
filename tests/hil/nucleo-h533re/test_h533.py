"""NUCLEO-H533RE: USB console and SSD1306 bench (tests/hil/small_cases.py)."""
import pytest

import small_cases

pytestmark = pytest.mark.hil


def test_commands(board):
    small_cases.check_commands(board)


def test_signals(board):
    small_cases.check_signals(board)


def test_health(board):
    small_cases.check_health(board)


def test_fault_capture(board):
    small_cases.check_fault_capture(board)


def test_watchdog_capture(board):
    small_cases.check_watchdog_capture(board)


def test_burst(board):
    small_cases.check_burst(board)


def test_reset_and_reconnect(board):
    small_cases.check_reset_and_reconnect(board)


def test_display(board):
    small_cases.check_display(board, 'H533')
