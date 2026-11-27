"""Board signals shared by both Nucleo suites: the user button and LD1-LD3.

The button is not pressed during automated runs, so it reads low (B1 has an
external pull-down). LEDs are written through `io write` and confirmed both
as the committed value and through readback, which samples the pin's input
register every 100 ms.
"""
import re
import time

VALUE = r'(\S+(?: \S+)?), (\d+) us old \(last attempt (\w+)\)'


def read(board, signal):
    match = board.query(board.uart, f'io read {signal}', rf'{signal}: (?:{VALUE}|never read \((\w+)\))')
    if match[1] is None:
        return None, None, match[4]
    return match[1], int(match[2]), match[3]


def check_button(board):
    board.query(board.uart, 'io signals', r'button id 1 in level ')
    value, age, status = read(board, 'button')
    assert (value, status) == ('low', 'ok'), (value, status)
    assert age < 100_000, age  # sampled every 20 ms
    match = board.query(board.uart, 'io stats',
                        r'button: (\d+)\.\d/s of 50\.0/s declared, samples=\d+ failures=0')
    assert 45 <= int(match[1]) <= 50, match[0]  # achieved against declared rate


def check_leds(board):
    for led in ('led1', 'led2', 'led3'):
        for state in ('true', 'false', 'true', 'false'):
            board.query(board.uart, f'io write {led} {state}', re.escape(f'> io write {led} {state}'))
            value, _, status = read(board, led)
            assert (value, status) == (state, 'ok'), (led, value, status)
            time.sleep(0.25)  # two readback periods
            board.query(board.uart, f'io read {led}', rf'{led} readback: {state}, \d+ us old')


def fresh_probe(board, timeout=5.0, max_age=300_000):
    """probe_V in volts from a sample newer than max_age, waiting for one."""
    deadline = time.monotonic() + timeout
    while True:
        value, age, status = read(board, 'probe_V')
        if status == 'ok' and value is not None and age < max_age:
            assert value.endswith(' V'), value
            return float(value[:-2])
        assert time.monotonic() < deadline, (value, age, status)
        time.sleep(0.1)
