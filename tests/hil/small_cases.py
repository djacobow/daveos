"""NUCLEO-H503RB and NUCLEO-H533RE: the USB console and the bench's SSD1306.

These boards are tested only through their USB CDC console (board.usb): no
UART, network, bootloader or debugger experiments. Each test starts from a
mass erase and the console image (board.factory). The SSD1306 checks are I2C
transport counts; what the panel shows still needs a person to look.
"""
import re
import time

import usb_cases


def check_commands(board):
    usb = board.usb
    board.query(usb, 'help', 'list all commands')
    board.query(usb, 'board version', 'Application ')
    board.query(usb, 'board timer 200000', 'Timer fired', timeout=5)
    board.query(usb, 'board led 1 toggle', 'LED 1')
    board.query(usb, 'board button', 'Button')
    rx, dropped = usb_cases.port1_counters(board, usb)
    assert rx > 0 and dropped == 0


def check_signals(board):
    """B1 reads low while not pressed (active high); LD2 follows writes."""
    usb = board.usb
    board.query(usb, 'io signals', r'button id \d+ in level ')
    board.query(usb, 'io read button', r'button: low, \d+ us old \(last attempt ok\)')
    for state in ('true', 'false', 'true', 'false'):
        board.query(usb, f'io write led1 {state}', re.escape(f'> io write led1 {state}'))
        time.sleep(0.25)  # two readback periods
        board.query(usb, 'io read led1', rf'led1 readback: {state}, \d+ us old')


def check_burst(board):
    usb_cases.check_burst(board, board.usb)


def check_reset_and_reconnect(board):
    board.usb.send(raw=b'board reset\r')
    time.sleep(0.5)
    board.usb_ready()
    board.query(board.usb, 'board timer 10000', 'Timer fired')


def check_display(board, label):
    usb = board.usb

    def counters():
        match = board.query(usb, 'io stats',
                            r'i2c1: reads=0 writes=(\d+) completed=(\d+) failed=(\d+) timeouts=(\d+)')
        return tuple(int(match[i]) for i in range(1, 5))

    # The status view starts at boot: one initialization plus 1 Hz frames.
    # These boards are ready within a second of reset, so wait for them.
    deadline = time.monotonic() + 5
    while counters()[0] < 34:
        assert time.monotonic() < deadline, counters()
        time.sleep(0.5)
    board.query(usb, 'display live off', 'Live display off')
    time.sleep(.25)  # let an accepted page sequence finish
    board.query(usb, 'io scan i2c1', r'I2C1.*scan|I2C1.*ACK', timeout=10)
    usb.watch_for(r'30 .*\*', timeout=5)  # 0x3c answers
    usb.watch_for(r'I2C scan complete', timeout=5)
    before = counters()

    def update(command):
        board.query(usb, command, re.escape('> ' + command))
        match = usb.watch_for(r'SSD1306 update complete|status busy|SSD1306: .*', timeout=5)
        assert match[0] == 'SSD1306 update complete'

    update('display init')
    for _ in range(5):
        update('display pattern')
        update('display clear')
        update(f'display text "DaveOS {label}"')
    after = counters()
    assert after[0] - before[0] == 258  # as on the H755: same driver and panel
    assert after[2:] == (111, 0)  # only the 111 unoccupied scan addresses NACK
    time.sleep(1.2)  # manual commands paused live updates
    assert counters() == after
    board.query(usb, 'display live on', 'Live display on')
    time.sleep(3.25)
    board.query(usb, 'display live off', 'Live display off')
    time.sleep(.25)
    resumed = counters()
    assert resumed[0] - after[0] in (48, 64)  # three or four 1 Hz frames
    assert resumed[2:] == after[2:]
    board.query(usb, 'display live on', 'Live display on')
