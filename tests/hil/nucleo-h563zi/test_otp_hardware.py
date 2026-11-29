"""Read-only real OTP qualification (tests/hil/otp_cases.py)."""
import pytest

import otp_cases

pytestmark = pytest.mark.hil


@pytest.fixture
def otp_board(hil_config, request):
    otp_cases.require(hil_config)
    return request.getfixturevalue('board')


def test_read_only_scan_and_reset(otp_board):
    otp_cases.check_read_only_scan_and_reset(otp_board)
