"""Read-only real OTP qualification, shared by every board whose chip has
OTP (the `otp` feature). Never send setter or lock commands.

The DUT may be provisioned. Do not assert erased data, zero locks, a particular
serial, or that an unfamiliar record is ours. Write/failure tests belong in the
host/flash emulators. Initial fuse write qualification is deliberate manual work.
"""
import json
import time

import build_config


def require(hil_config):
    build_config.require(hil_config['build'], 'otp',
                         reason="the chip's OTP with provisioning disabled")


def scan(board, stream):
    records = []
    for index in range(32):
        match = board.query(stream, f'otp_hw inspect {index}',
                            rf'block {index}: virgin (\d+) programmed (\d+) unreadable (\d+) locked (yes|no) crc ([0-9a-f]{{8}})')
        result = match.groups()
        assert sum(int(n) for n in result[:3]) == 32
        records.append(result)
    return records


def check_read_only_scan_and_reset(board):
    """Scan all 32 blocks twice and across a reset; nothing may change."""
    small = build_config.small(board.config)
    stream = board.usb if small else board.uart
    board.query(stream, 'otp status', 'backend stm32h5-otp-readonly, ready yes')
    board.query(stream, 'otp serial', r'serial: .*')
    before = scan(board, stream)
    assert scan(board, stream) == before
    if small:
        board.usb.send(raw=b'board reset\r')
        time.sleep(0.5)
        board.usb_ready()
        stream = board.usb
    else:
        board.uart.drain()
        board.uart.send('board reset')
        board.ready()
    assert scan(board, stream) == before
    board.query(stream, 'health fault', 'No retained failure')
    (board.output / 'otp-audit.json').write_text(json.dumps(before, indent=2) + '\n')
