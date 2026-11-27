"""Two-board remote bus: the H563 and H755 on one LAN, each serving its I2C1
and LD3 and using the other's (feature remote-bus, docs/spec/io.md).

Run with --hil --hil-pair <pair.toml> (tests/hil/pair.toml.example); both
OpenOCD servers must be running. Addresses come from `net status`, never
from configuration: the client finds its server by broadcast.
"""
import re
import statistics
import time

import pytest

import signal_cases

pytestmark = pytest.mark.hil

# H563 GPIOG input register (LD3 is PG4), nonsecure alias per the CMSIS header.
GPIOG_IDR = 0x42021810


def address(board):
    match = board.query(board.uart, 'net status', r'ready, link \S+ \S+ duplex, IP (\d+\.\d+\.\d+\.\d+)',
                        timeout=15)
    return match[1]


def link_up(board, node, generation=1, timeout=15):
    deadline = time.monotonic() + timeout
    pattern = rf'#\d+ id \d+ {node} daveos/remote-bus (\w+) gen (\d+)'
    while True:
        match = board.query(board.uart, 'io tree', pattern)
        if match[1] == 'ready' and int(match[2]) >= generation:
            return int(match[2])
        assert time.monotonic() < deadline, match[0]
        time.sleep(0.5)


def volts(board, signal):
    value, age, status = signal_cases.read(board, signal)
    assert status == 'ok' and value.endswith(' V') and age < 1_000_000, (value, age, status)
    return float(value[:-2])


def test_links_come_up_by_discovery(pair):
    h563, h755 = pair['h563'], pair['h755']
    addresses = {name: address(board) for name, board in pair.items()}
    print(f'addresses {addresses}')
    assert addresses['h563'] != addresses['h755']
    link_up(h755, 'h563')
    link_up(h563, 'h755')


def test_h755_reads_the_h563_mcp3425(pair):
    """The same driver over the remote bus agrees with the direct read (2 LSB)."""
    h563, h755 = pair['h563'], pair['h755']
    link_up(h755, 'h563')
    direct, remote = [], []
    for _ in range(10):
        direct.append(volts(h563, 'probe_V'))
        remote.append(volts(h755, 'remote_V'))
        time.sleep(0.25)
    difference = abs(statistics.median(direct) - statistics.median(remote))
    print(f'direct median {statistics.median(direct):.6f} V, remote median '
          f'{statistics.median(remote):.6f} V, difference {difference * 1e6:.1f} uV')
    assert difference <= 125e-6, (direct, remote)
    match = h755.query(h755.uart, 'io stats',
                       r'h563: round trips=(\d+) average=(\d+) us max=(\d+) us')
    print(f'H755 -> H563 round trips {match[1]}, average {match[2]} us, max {match[3]} us')
    h755.query(h755.uart, 'io stats', r'h563: reads=\d+ writes=\d+ completed=\d+ failed=\d+ timeouts=0')


def test_h563_drives_the_h755_ssd1306(pair):
    """Panel init and full-frame page writes (129-byte transfers) over the
    remote bus. Visual output is not checked."""
    h563, h755 = pair['h563'], pair['h755']
    link_up(h563, 'h755')
    # Stop the H755's own status frames so they do not hold its bus lease.
    h755.query(h755.uart, 'display live off', 'Live display off')
    time.sleep(0.25)

    def update(command):
        h563.query(h563.uart, command, re.escape('> ' + command))
        match = h563.uart.watch_for(r'SSD1306 update complete|status busy|SSD1306: .*', timeout=10)
        assert match[0] == 'SSD1306 update complete', match[0]

    update('display init')
    for _ in range(3):
        update('display pattern')
        update('display text remote-bus')
        update('display clear')
    match = h563.query(h563.uart, 'io stats',
                       r'h755: round trips=(\d+) average=(\d+) us max=(\d+) us')
    print(f'H563 -> H755 round trips {match[1]}, average {match[2]} us, max {match[3]} us')
    h563.query(h563.uart, 'io stats', r'h755: reads=\d+ writes=\d+ completed=\d+ failed=0 timeouts=0')
    h755.query(h755.uart, 'display live on', 'Live display on')


def test_remote_gpio_drives_the_other_led(pair):
    h563, h755 = pair['h563'], pair['h755']
    link_up(h755, 'h563')
    for state in ('true', 'false', 'true', 'false'):
        h755.query(h755.uart, f'io write remote_led {state}', re.escape(f'> io write remote_led {state}'))
        deadline = time.monotonic() + 3
        while True:
            value, _, status = signal_cases.read(h755, 'remote_led')
            if (value, status) == (state, 'ok'):
                break
            assert time.monotonic() < deadline, (value, status)
            time.sleep(0.1)
        time.sleep(0.3)  # readback samples every 100 ms over the link
        h755.query(h755.uart, 'io read remote_led', rf'remote_led readback: {state}, \d+ us old')
        # The H563's own input register agrees.
        idr = int(h563.control(f'mdw {GPIOG_IDR}').split(':')[1].split()[0], 16)
        assert bool(idr & (1 << 4)) == (state == 'true'), hex(idr)


def test_server_restart_is_recovered(pair):
    h563, h755 = pair['h563'], pair['h755']
    generation = link_up(h755, 'h563')
    volts(h755, 'remote_V')
    # A debugger reset of the server board: the client sees the link fail
    # (or the new session), goes unavailable, and recovers.
    h563.uart.drain()
    h563.control('reset run')
    h563.ready()
    link_up(h755, 'h563', generation + 1, timeout=30)
    deadline = time.monotonic() + 5
    while True:
        value, age, status = signal_cases.read(h755, 'remote_V')
        if status == 'ok' and age < 400_000:
            break
        assert time.monotonic() < deadline, (value, age, status)
        time.sleep(0.2)
    h755.query(h755.uart, 'health fault', 'No retained failure')
